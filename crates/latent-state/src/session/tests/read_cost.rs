//! A single slow snapshot overlaps a writer. Every timed reader opens its own
//! fresh query and releases all cursors and the physical view before returning.
use super::*;
use std::time::Instant;

fn fresh(fixture: &Fixture) -> (ReadView, StateSession) {
    fixture.in_scope(
        StateScope {
            mode: StateMode::Query,
            ..fixture.scope.clone()
        },
        SessionLimits::default(),
    )
}

fn page_cost(fixture: &Fixture, prefix: &[u8], limit: u32, expected: usize) -> usize {
    let (view, mut query) = fresh(fixture);
    let mut next = None;
    let mut seen = 0;
    loop {
        let page = query
            .scan(
                &view,
                prefix,
                next.as_ref(),
                limit,
                contract::PAGE_BYTES,
                allow,
            )
            .unwrap();
        for entry in &page.entries {
            assert_eq!(entry.key, [b'p', u8::try_from(seen).unwrap()]);
            assert_eq!(entry.value.value.bytes, [3; 32]);
            seen += 1;
        }
        next = page.continuation;
        if next.is_none() {
            break;
        }
    }
    assert_eq!(seen, expected);
    assert_eq!(query.charged_bytes().1, 0);
    query.charged_bytes().0
}

fn point(fixture: &Fixture, key: &[u8], length: Option<usize>) -> usize {
    let (view, mut query) = fresh(fixture);
    let value = query.get(&view, key, allow).unwrap();
    assert_eq!(value.map(|v| v.value.bytes.len()), length);
    query.charged_bytes().0
}

fn measure(label: &str, count: usize, mut read: impl FnMut() -> usize) {
    let charge = read();
    let mut values = Vec::with_capacity(count);
    let started = Instant::now();
    for _ in 0..count {
        let start = Instant::now();
        assert_eq!(read(), charge);
        values.push(start.elapsed().as_nanos());
    }
    let wall = started.elapsed().as_nanos();
    values.sort_unstable();
    println!(
        "fresh-read {label} {count} {charge} {wall} {} {}",
        values[count / 2],
        values[(count * 99).div_ceil(100) - 1]
    );
}

#[test]
fn fresh_reads_cover_point_size_and_page_boundaries_while_a_prior_view_is_pinned() {
    let fixture = Fixture::new();
    let (prior, mut paused) = fresh(&fixture);
    let (view, mut writer) = fixture.session();
    for i in 0..96u8 {
        writer
            .put(&view, vec![b'p', i], value(&[3; 32]), allow)
            .unwrap();
    }
    commit(&fixture.store, &view, writer).unwrap();
    drop(view);
    fixture.write(&[(b"large", Some(&vec![4; contract::VALUE_BYTES]))]);
    let version = fixture
        .store
        .snapshot()
        .unwrap()
        .get(&namespace_key(&fixture.scope).unwrap())
        .unwrap();
    let n = if std::env::var_os("LSF_MEASURE_STATE_SCANS").is_some() {
        256
    } else {
        2
    };
    measure("miss", n, || point(&fixture, b"missing", None));
    measure("point", n, || point(&fixture, b"p\0", Some(32)));
    measure("maximum", n, || {
        point(&fixture, b"large", Some(contract::VALUE_BYTES))
    });
    measure("empty", n, || page_cost(&fixture, b"none", 8, 0));
    measure("single", n, || page_cost(&fixture, b"p\0", 8, 1));
    measure("wide", n, || page_cost(&fixture, b"p", 128, 96));
    measure("paged", n, || page_cost(&fixture, b"p", 8, 96));
    assert!(paused
        .scan(&prior, b"p", None, 8, contract::PAGE_BYTES, allow)
        .unwrap()
        .entries
        .is_empty());
    assert_eq!(
        fixture
            .store
            .snapshot()
            .unwrap()
            .get(&namespace_key(&fixture.scope).unwrap())
            .unwrap(),
        version
    );
}
