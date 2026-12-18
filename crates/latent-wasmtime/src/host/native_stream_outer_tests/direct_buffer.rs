use super::*;
use latent_core::ActivationBudget;
use wasmtime::AsContextMut;

const FIRST: usize = 4093;
const SECOND: usize = 16381;

#[derive(Clone, Copy)]
enum Delivery {
    Resize,
    Refuse,
    Recover,
}

struct DirectProducer {
    budget: ActivationBudget,
    before: Arc<AtomicU64>,
    delivery: Delivery,
    observations: Option<Arc<Observations>>,
}

impl<D: 'static> StreamProducer<D> for DirectProducer {
    type Item = u8;
    type Buffer = Option<u8>;

    fn poll_produce<'a>(
        self: Pin<&mut Self>,
        _cx: &mut Context<'_>,
        mut store: StoreContextMut<'a, D>,
        mut dst: Destination<'a, u8, Option<u8>>,
        _finish: bool,
    ) -> Poll<wasmtime::Result<StreamResult>> {
        self.before.store(self.budget.host_memory_bytes(), SeqCst);
        if matches!(self.delivery, Delivery::Refuse) {
            let mut view = dst.as_direct(store, MIB as usize);
            if let Some(byte) = view.remaining().first_mut() {
                *byte = 42;
                view.mark_written(1);
            } else {
                let error = std::io::Write::write(&mut view, &[42]).unwrap_err();
                assert_eq!(error.kind(), std::io::ErrorKind::OutOfMemory);
                view.mark_written(0);
            }
        } else {
            {
                let mut first = dst.reborrow().as_direct(store.as_context_mut(), FIRST);
                assert_eq!(first.remaining().len(), FIRST);
                first.remaining()[0] = 42;
            }
            if matches!(self.delivery, Delivery::Recover) {
                let consumed = self.budget.host_memory_bytes();
                let result = dst
                    .reborrow()
                    .try_as_direct(store.as_context_mut(), MIB as usize);
                let error = result
                    .err()
                    .expect("a full new buffer cannot fit with a live Store");
                denial(&error, MIB, consumed, MIB + OWNER);
                assert_eq!(self.budget.host_memory_bytes(), consumed);
            }
            if let Some(observations) = &self.observations {
                // Both allocations must be admitted during a growth copy.
                let ordinal = requests(observations).len() + 1;
                let original = observations.clone();
                observations.before_request(ordinal, move |bytes| {
                    assert_eq!(bytes, SECOND);
                    let rows = allocation_rows(&original);
                    let first = rows.iter().find(|row| row.bytes == FIRST).unwrap();
                    assert!(first.admitted && first.confirmed && !first.released);
                });
            }
            {
                let mut bigger = dst
                    .reborrow()
                    .try_as_direct(store.as_context_mut(), SECOND)?;
                assert_eq!(bigger.remaining().len(), SECOND);
                assert_eq!(bigger.remaining()[0], 42);
                assert!(bigger.remaining()[FIRST..].iter().all(|byte| *byte == 0));
            }
            let mut smaller = dst.as_direct(store, 1);
            assert_eq!(smaller.remaining(), &[42]);
            smaller.mark_written(1);
        }
        Poll::Ready(Ok(StreamResult::Dropped))
    }
}

#[tokio::test]
async fn host_direct_buffer_growth_reuses_capacity_and_retires_its_original_charge() {
    let engine = engine();
    let original = budget(MIB);
    let observed = Arc::new(Observations::default());
    let mut store = store(&engine, &original, &observed).unwrap();
    warm(&mut store).await;
    let (producer, consumer) = gates();
    let before = Arc::new(AtomicU64::new(0));
    StreamReader::new(
        &mut store,
        DirectProducer {
            budget: original.clone(),
            before: before.clone(),
            delivery: Delivery::Resize,
            observations: Some(observed.clone()),
        },
    )
    .unwrap()
    .pipe(&mut store, Consumer(consumer.clone()))
    .unwrap();
    consumer.ready.store(false, SeqCst);
    tokio::time::timeout(
        Duration::from_secs(5),
        store.run_concurrent(async |_| {
            while consumer.polls.load(SeqCst) == 0 {
                tokio::task::yield_now().await;
            }
        }),
    )
    .await
    .unwrap()
    .unwrap();
    let pending = allocation_rows(&observed);
    let first = pending.iter().find(|row| row.bytes == FIRST).unwrap();
    let second = pending.iter().find(|row| row.bytes == SECOND).unwrap();
    assert!(first.released && second.confirmed && !second.released);
    assert!(original.host_memory_bytes() >= SECOND as u64 + OWNER);
    consumer.release();
    drive(&mut store, &producer, &consumer).await.unwrap();
    assert_eq!(consumer.payload.load(SeqCst), 42);
    drop(store);
    assert_eq!(original.host_memory_bytes(), 0);
    assert_eq!(original.outstanding_reservations(), 0);
    let rows = allocation_rows(&observed);
    for size in [FIRST, SECOND] {
        let matching: Vec<_> = rows.iter().filter(|row| row.bytes == size).collect();
        assert_eq!(
            matching.len(),
            1,
            "direct buffer must reserve the original byte length"
        );
        assert!(matching[0].admitted && matching[0].confirmed && matching[0].released);
    }
    assert!(before.load(SeqCst) > 0);
}

#[tokio::test]
async fn host_direct_buffer_original_budget_refusal_cannot_deliver_a_byte() {
    let engine = engine();
    let original = budget(MIB);
    let observed = Arc::new(Observations::default());
    let mut first = store(&engine, &original, &observed).unwrap();
    warm(&mut first).await;
    let (producer, consumer) = gates();
    let before = Arc::new(AtomicU64::new(0));
    StreamReader::new(
        &mut first,
        DirectProducer {
            budget: original.clone(),
            before: before.clone(),
            delivery: Delivery::Refuse,
            observations: None,
        },
    )
    .unwrap()
    .pipe(&mut first, Consumer(consumer.clone()))
    .unwrap();
    let error = drive(&mut first, &producer, &consumer).await.unwrap_err();
    denial(&error, MIB, before.load(SeqCst), MIB + OWNER);
    assert_eq!(consumer.polls.load(SeqCst), 0);
    assert_eq!(consumer.payload.load(SeqCst), 0);
    let rows = allocation_rows(&observed);
    let refused: Vec<_> = rows
        .iter()
        .filter(|row| row.bytes == MIB as usize)
        .collect();
    assert_eq!(refused.len(), 1);
    assert!(!refused[0].admitted && !refused[0].confirmed);
    drop(first);
    assert_eq!(original.host_memory_bytes(), 0);
    assert_eq!(original.outstanding_reservations(), 0);
}

#[tokio::test]
async fn host_direct_buffer_fallible_refusal_keeps_the_original_bytes_and_owner() {
    let engine = engine();
    let original = budget(MIB);
    let observed = Arc::new(Observations::default());
    let mut store = store(&engine, &original, &observed).unwrap();
    warm(&mut store).await;
    let (producer, consumer) = gates();
    StreamReader::new(
        &mut store,
        DirectProducer {
            budget: original.clone(),
            before: Arc::new(AtomicU64::new(0)),
            delivery: Delivery::Recover,
            observations: Some(observed.clone()),
        },
    )
    .unwrap()
    .pipe(&mut store, Consumer(consumer.clone()))
    .unwrap();
    drive(&mut store, &producer, &consumer).await.unwrap();
    assert_eq!(consumer.payload.load(SeqCst), 42);
    drop(store);
    assert_eq!(original.host_memory_bytes(), 0);
    assert_eq!(original.outstanding_reservations(), 0);
    let rows = allocation_rows(&observed);
    assert_eq!(
        rows.iter()
            .filter(|row| !row.admitted && row.bytes == MIB as usize)
            .count(),
        1
    );
    assert!(rows.iter().all(|row| !row.admitted || row.released));
}

#[tokio::test]
async fn host_direct_buffer_without_a_memory_binding_preserves_ordinary_delivery() {
    let engine = engine();
    let mut store = Store::new(&engine, ());
    warm(&mut store).await;
    let (producer, consumer) = gates();
    StreamReader::new(
        &mut store,
        DirectProducer {
            budget: budget(MIB),
            before: Arc::new(AtomicU64::new(0)),
            delivery: Delivery::Resize,
            observations: None,
        },
    )
    .unwrap()
    .pipe(&mut store, Consumer(consumer.clone()))
    .unwrap();
    drive(&mut store, &producer, &consumer).await.unwrap();
    assert_eq!(consumer.payload.load(SeqCst), 42);
}
