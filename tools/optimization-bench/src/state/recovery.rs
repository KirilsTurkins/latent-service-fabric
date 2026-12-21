//! Response loss is injected between RPC receipt and delivery to the caller.
//! No receipt or version from that first reply reaches the recovery process.
use super::{Call, Client, Instant, Kind, Result, Row, View};

pub(super) async fn exercise(client: &Client, reopen: bool) -> Result<Vec<Row>> {
    let start = Instant::now();
    let mut rows = Vec::new();
    let command = Call {
        index: 0,
        entity: 0,
        warmup: false,
        kind: Kind::Update,
    };
    if !reopen {
        let mut lost = super::drive::issue(client.clone(), command, None, start, 0).await;
        {
            let committed = lost.result.as_ref().map_err(|_| "not-committed")?;
            if committed.value != 1 || committed.version != 3 || committed.replayed {
                return Err("wrong-original");
            }
        }
        lost.result = Err("lost-after-commit");
        return Ok(vec![lost]);
    }
    let mut minimum = None;
    for call in [
        Call {
            kind: Kind::Lookup,
            ..command
        },
        command,
        Call {
            entity: 1,
            ..command
        },
        Call {
            kind: Kind::Stale,
            index: 1,
            ..command
        },
        Call {
            kind: Kind::Stale,
            index: 1,
            ..command
        },
        Call {
            kind: Kind::Query,
            ..command
        },
        Call {
            kind: Kind::Query,
            entity: 1,
            ..command
        },
        Call {
            kind: Kind::Lookup,
            ..command
        },
    ] {
        let view = if call.kind == Kind::Query {
            minimum.clone()
        } else {
            None
        };
        let row =
            super::drive::issue(client.clone(), call, view, start, super::elapsed(start)).await;
        if rows.is_empty() {
            let found = row.result.as_ref().map_err(|_| "missing-original")?;
            minimum = Some(View {
                generation: found.version,
                token: found.token.clone(),
            });
        }
        rows.push(row);
    }
    Ok(rows)
}
