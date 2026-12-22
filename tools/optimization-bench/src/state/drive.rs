use super::{
    elapsed, Call, Client, Duration, Endpoint, Instant, Kind, MetadataValue, Plan, Result, Row,
    View, DEADLINE, ENTITIES, LIMIT,
};
use tokio::task::JoinSet;

fn newest(current: &mut Option<View>, row: &Row) {
    if let Ok(result) = &row.result {
        if current
            .as_ref()
            .is_none_or(|v| result.version > v.generation)
        {
            *current = Some(View {
                generation: result.version,
                token: result.token.clone(),
            });
        }
    }
}

pub(super) async fn issue(
    client: Client,
    call: Call,
    view: Option<View>,
    start: Instant,
    intended_ns: u64,
) -> Row {
    let dispatch_ns = Some(elapsed(start));
    let minimum = view.as_ref().map_or(0, |v| v.generation);
    let result = tokio::time::timeout(DEADLINE, client.execute(call, view))
        .await
        .unwrap_or(Err("timeout"));
    Row {
        kind: call.kind,
        index: call.index,
        entity: call.entity,
        warmup: call.warmup,
        minimum,
        intended_ns,
        dispatch_ns,
        finished_ns: elapsed(start),
        result,
    }
}

async fn audit(client: &Client, plan: &Plan, rows: &mut Vec<Row>) -> Result<()> {
    // All reads occur after a physical restart. Work is bounded separately
    // from the scored interval. Recover every durable identity, including seeds.
    let mut view = None;
    let start = Instant::now();
    for index in 0..(plan.offers + ENTITIES) {
        let mut call = if index < ENTITIES {
            seed(index)
        } else {
            Call::trace(plan.mode, index - ENTITIES)
        };
        if call.kind != Kind::Update {
            continue;
        }
        call.kind = Kind::Lookup;
        // A recovery request can occupy the entire reserved byte permit.
        // Reconcile all identities in order without competing for that permit.
        let row = issue(client.clone(), call, None, start, elapsed(start)).await;
        newest(&mut view, &row);
        rows.push(row);
    }
    rows.push(issue(client.clone(), seed(0), None, start, elapsed(start)).await);
    for entity in 0..ENTITIES {
        let call = Call {
            kind: Kind::Query,
            index: entity,
            entity,
            warmup: false,
        };
        rows.push(issue(client.clone(), call, view.clone(), start, elapsed(start)).await);
    }
    Ok(())
}

fn seed(index: u32) -> Call {
    Call {
        index,
        kind: Kind::Update,
        entity: index,
        warmup: true,
    }
}

async fn collect(
    tasks: &mut JoinSet<Row>,
    view: &mut Option<View>,
    rows: &mut Vec<Row>,
) -> Result<()> {
    let row = tasks
        .join_next()
        .await
        .ok_or("lost-task")?
        .map_err(|_| "driver-task")?;
    newest(view, &row);
    rows.push(row);
    Ok(())
}

pub(super) async fn run(plan: Plan) -> Result<super::Report> {
    let channel = Endpoint::from_shared(format!("http://{}", plan.address))
        .map_err(|_| "address")?
        .connect_timeout(Duration::from_secs(3))
        .buffer_size(LIMIT)
        .connect()
        .await
        .map_err(|_| "connect")?;
    let mut token =
        MetadataValue::try_from(format!("Bearer {}", plan.token)).map_err(|_| "token")?;
    token.set_sensitive(true);
    let client = Client {
        channel,
        token,
        component: plan.component.clone(),
        publication: plan.publication.clone(),
    };
    if plan.mode == super::Mode::Recovery {
        return super::recovery::exercise(&client, plan.verify)
            .await
            .map(super::Report::Series);
    }
    if plan.mode == super::Mode::Contention {
        return super::contention::exercise(&client, plan.offers)
            .await
            .map(super::Report::Contention);
    }
    let mut rows = Vec::with_capacity(plan.offers as usize + 33);
    if plan.verify {
        audit(&client, &plan, &mut rows).await?;
        return Ok(super::Report::Series(rows));
    }
    let warmup = Instant::now();
    let mut view = None;
    for index in 0..ENTITIES {
        let row = issue(client.clone(), seed(index), None, warmup, elapsed(warmup)).await;
        newest(&mut view, &row);
        row.result.as_ref().map_err(|error| *error)?;
        rows.push(row);
    }
    let mut tasks = JoinSet::new();
    // block_on runs the pacer on the caller thread. Two runtime workers drive
    // the channel while the caller waits for absolute monotonic offsets.
    let start = Instant::now();
    for index in 0..plan.offers {
        let call = Call::trace(plan.mode, index);
        let intended_ns = u64::from(index) * (1_000_000_000 / u64::from(plan.rate));
        let target = start + Duration::from_nanos(intended_ns);
        if let Some(wait) = target.checked_duration_since(Instant::now()) {
            // Slow state workloads leave the pacer asleep for milliseconds.
            // Wake early on virtualized hosts and cover the last fraction of
            // the interval on the dedicated client, outside the node cgroup.
            if wait > Duration::from_micros(700) {
                std::thread::sleep(wait.saturating_sub(Duration::from_micros(650)));
            }
            while Instant::now() < target {
                std::hint::spin_loop();
            }
        }
        while let Some(done) = tasks.try_join_next() {
            let row = done.map_err(|_| "driver-task")?;
            newest(&mut view, &row);
            rows.push(row);
        }
        if tasks.len() >= LIMIT {
            rows.push(Row {
                index,
                kind: call.kind,
                entity: call.entity,
                warmup: false,
                minimum: 0,
                intended_ns,
                dispatch_ns: None,
                finished_ns: elapsed(start),
                result: Err("client-overload"),
            });
            continue;
        }
        let minimum = if call.kind == Kind::Query {
            view.clone()
        } else {
            None
        };
        tasks.spawn(issue(client.clone(), call, minimum, start, intended_ns));
    }
    while !tasks.is_empty() {
        collect(&mut tasks, &mut view, &mut rows).await?;
    }
    Ok(super::Report::Series(rows))
}
