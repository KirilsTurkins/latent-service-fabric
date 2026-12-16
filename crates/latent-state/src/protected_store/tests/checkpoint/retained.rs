//! Candidate preflight reads the stopped store, mode and checkpoint together.
use super::*;

struct Installed {
    _store: tempfile::TempDir,
    config: ProtectedStoreConfig,
    external: tempfile::TempDir,
    record: ExternalCheckpoint,
}

impl Installed {
    fn new() -> Self {
        let (store, config) = fixture();
        let external = external();
        let owner = bound(config.clone());
        let marker = wait(
            owner
                .ensure_state_mode_marker(identity(), keeper(&owner))
                .unwrap(),
        )
        .unwrap()
        .unwrap();
        assert!(marker.created_here);
        let checkpoint = open(&owner, &external, witness(&owner));
        seed_owner(&owner, 3, 4000);
        let (checkpoint, record) = wait(
            owner
                .advance_checkpoint(checkpoint, None, 2, observed)
                .unwrap(),
        )
        .unwrap();
        wait(checkpoint.retire());
        assert!(finish(&owner).clean);
        Self {
            _store: store,
            config,
            external,
            record: record.unwrap(),
        }
    }

    fn check(
        &self,
        inventory: impl FnOnce() -> Option<InboxCustodyWatermark>,
    ) -> Result<(), ProtectedStoreError> {
        let clock = TestClock::new(1000, Instant::now(), 1);
        let native = NativeCapacityOwner::with_clock(
            NativeCapacityLimits::default(),
            Arc::new(clock.clone()),
        )
        .unwrap();
        let original = native
            .reserve(
                NativeAdmissionClass::Recovery,
                NativeReservationRequest {
                    work_bytes: self.config.startup_memory_bytes(65_536).unwrap(),
                    ..NativeReservationRequest::default()
                },
                clock.monotonic_now() + WATCHDOG,
            )
            .unwrap();
        let memory = ProtectedStoreStartupMemory::new(&native, Arc::new(original)).unwrap();
        self.config.check_retained_installation(
            memory,
            65_536,
            &ProtectedCheckpointConfig {
                root: self.external.path().to_path_buf(),
            },
            &identity(),
            observed,
            |_| Ok(inventory()),
        )
    }
}

#[test]
fn same_view_requires_the_current_dispatch_floor_and_complete_inbox_inventory() {
    let installed = Installed::new();
    installed.check(|| None).unwrap();
    let path = installed.external.path().join(CHECKPOINT_NAME);
    let custody = InboxCustodyWatermark {
        generation: 1,
        digest: [9; 32],
    };
    assert!(installed.check(|| Some(custody)).is_err());
    let bound = installed
        .record
        .advance_inbox_custody(custody)
        .unwrap()
        .encode();
    fs::write(&path, &bound).unwrap();
    installed.check(|| Some(custody)).unwrap();
    assert!(installed.check(|| None).is_err());
    assert!(installed
        .check(|| Some(InboxCustodyWatermark {
            generation: 1,
            digest: [6; 32]
        }))
        .is_err());
    assert_eq!(fs::read(&path).unwrap(), bound);
    for different in [
        ExternalCheckpoint::initial(identity(), 2, 4, 4000).unwrap(),
        ExternalCheckpoint::initial(identity(), 2, 3, 4001).unwrap(),
        ExternalCheckpoint::initial(StoreIdentity::new("other".into()).unwrap(), 2, 3, 4000)
            .unwrap(),
    ] {
        fs::write(&path, different.encode()).unwrap();
        assert!(installed.check(|| None).is_err());
        assert_eq!(fs::read(&path).unwrap(), different.encode());
    }
}

#[test]
fn candidate_cannot_replace_missing_mode_checkpoint_or_lock() {
    let installed = Installed::new();
    for path in [
        installed.config.root.join(STATE_MODE_FILE),
        installed.external.path().join(CHECKPOINT_NAME),
        installed
            .external
            .path()
            .join("transaction-checkpoint-owner.lock"),
    ] {
        let saved = path.with_extension("before");
        fs::rename(&path, &saved).unwrap();
        assert!(installed.check(|| None).is_err());
        assert!(!path.exists());
        fs::rename(&saved, &path).unwrap();
    }
    installed.check(|| None).unwrap();
}

#[test]
fn changed_marker_or_checkpoint_bytes_on_the_same_inode_refuse_activation() {
    for mutate_marker in [false, true] {
        let installed = Installed::new();
        let path = if mutate_marker {
            installed.config.root.join(STATE_MODE_FILE)
        } else {
            installed.external.path().join(CHECKPOINT_NAME)
        };
        let mut changed = fs::read(&path).unwrap();
        changed[0] ^= 1;
        assert!(installed
            .check(|| {
                fs::write(&path, &changed).unwrap();
                None
            })
            .is_err());
        assert_eq!(fs::read(path).unwrap(), changed);
    }
}

#[test]
fn locked_checkpoint_and_substitution_during_inventory_both_refuse_activation() {
    let installed = Installed::new();
    let lock = fs::File::open(
        installed
            .external
            .path()
            .join("transaction-checkpoint-owner.lock"),
    )
    .unwrap();
    lock.try_lock().unwrap();
    assert!(installed
        .check(|| panic!("must hold both locks first"))
        .is_err());
    drop(lock);
    let path = installed.external.path().join(CHECKPOINT_NAME);
    let replacement = installed.external.path().join("replacement");
    fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .mode(0o600)
        .open(&replacement)
        .unwrap();
    fs::write(&replacement, installed.record.encode()).unwrap();
    assert!(installed
        .check(|| {
            fs::rename(&replacement, &path).unwrap();
            None
        })
        .is_err());
    assert_eq!(fs::read(&path).unwrap(), installed.record.encode());
}
