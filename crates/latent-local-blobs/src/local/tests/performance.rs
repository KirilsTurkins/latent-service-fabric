use super::*;
use sha2::{Digest, Sha256};
use std::time::Instant;

#[test]
#[ignore = "opt-in fixed-content local blob benchmark"]
fn local_transfer_sizes() {
    const WINDOW: usize = 4096;
    const MAXIMUM: usize = 131_072;
    for length in [1, WINDOW - 1, WINDOW, WINDOW + 1, 4 * WINDOW, MAXIMUM] {
        let root = temporary_root();
        let owner = LocalBlobStore::open(
            root.path(),
            "private",
            LocalBlobLimits {
                maximum_chunk_bytes: WINDOW,
                maximum_object_bytes: MAXIMUM as u64,
                maximum_stage_bytes: MAXIMUM as u64,
                maximum_disk_bytes: (4 * MAXIMUM) as u64,
                ..limits()
            },
        )
        .unwrap();
        let source: Vec<u8> = (0..length).map(|i| (i % 251) as u8).collect();
        let expected = Sha256::digest(&source);
        let start = Instant::now();
        let mut writer = owner
            .create(
                &scope(),
                "application/octet-stream",
                Some(length as u64),
                &|| Ok(()),
            )
            .unwrap();
        for part in source.chunks(WINDOW) {
            writer.write(writer.written(), part, &|| Ok(())).unwrap();
        }
        let write = start.elapsed();
        let seal = Instant::now();
        let reference = writer.seal(&|| Ok(())).unwrap();
        let sealed = seal.elapsed();
        let open = Instant::now();
        let reader = owner.open_read(&scope(), &reference, &|| Ok(())).unwrap();
        let verified = open.elapsed();
        let mut hash = Sha256::new();
        let mut first = None;
        let mut offset = 0;
        let mut count = 0;
        let fetch = Instant::now();
        while offset < length {
            let bytes = read(&reader, offset as u64, WINDOW.min(length - offset) as u64).unwrap();
            assert!(!bytes.is_empty());
            first.get_or_insert_with(|| open.elapsed());
            hash.update(&bytes);
            offset += bytes.len();
            count += 1;
        }
        let elapsed = fetch.elapsed();
        assert_eq!(offset, length);
        assert_eq!(hash.finalize(), expected);
        drop(reader);
        assert_eq!(owner.snapshot().unwrap().handles, 0);
        println!("blob bytes={length} chunks={count} write_ns={} seal_ns={} verified_open_ns={} first_ns={} read_ns={}",
                 write.as_nanos(), sealed.as_nanos(), verified.as_nanos(), first.unwrap().as_nanos(), elapsed.as_nanos());
    }
}
