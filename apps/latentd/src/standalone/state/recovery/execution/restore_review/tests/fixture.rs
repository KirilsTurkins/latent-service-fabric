use super::*;
use latent_core::{StateNamespaceId, TenantId};
use latent_state::{
    embedded::{EmbeddedStore, RowMutation, StoreLimits},
    namespace::{
        history::NamespaceHistory, NamespaceQuota, NamespaceRecord, NamespaceTransition,
    },
};

pub(super) struct Fixture {
    pub store: EmbeddedStore,
    pub namespace_key: RowKey,
    pub history_key: RowKey,
    pub expected_view: Vec<u8>,
    pub snapshot: String,
    pub window: String,
    _root: tempfile::TempDir,
}

impl Fixture {
    pub fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let file = std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .create_new(true)
            .open(root.path().join("review.redb"))
            .unwrap();
        let store = EmbeddedStore::open_file(
            file,
            StoreLimits {
                cache_bytes: 1024 * 1024,
                ..StoreLimits::default()
            },
        )
        .unwrap();
        let namespace = NamespaceRecord::create(
            TenantId("tenant".into()),
            StateNamespaceId("business".into()),
            format!("sha256:{}", "1".repeat(64)),
            NamespaceQuota::default(),
        )
        .unwrap();
        let namespace = namespace
            .transition(namespace.version, &NamespaceTransition::Quiesce, 0)
            .unwrap();
        let history = NamespaceHistory::initial(&namespace);
        let history = history.restored_after(&history).unwrap();
        let namespace_key = RowKey {
            family: Family::Namespace,
            key: namespace_record_key(&namespace.tenant, &namespace.id).unwrap(),
        };
        let history_key = history_key(
            &namespace.tenant,
            &namespace.id,
            namespace.version.incarnation,
        )
        .unwrap();
        store
            .apply(AtomicBatch {
                expectations: vec![],
                mutations: vec![
                    RowMutation {
                        key: namespace_key.clone(),
                        value: Some(namespace.encode().unwrap()),
                    },
                    RowMutation {
                        key: history_key.clone(),
                        value: Some(history.encode().unwrap()),
                    },
                ],
            })
            .unwrap();
        let guard = RecoveryGuard::staging([1; 32], [2; 32], [3; 32]).unwrap();
        store.apply(guard.prepare_staging().unwrap()).unwrap();
        store.apply(guard.prepare_completed().unwrap()).unwrap();
        let view = store.snapshot().unwrap();
        let observed =
            NamespaceRecoveryView::capture(&view, &namespace.tenant, &namespace.id).unwrap();
        let expected_view = observed.view_token().unwrap();
        drop(view);
        Self {
            store,
            namespace_key,
            history_key,
            expected_view,
            snapshot: digest([2; 32]),
            window: digest([3; 32]),
            _root: root,
        }
    }

    pub fn observed(&self, view: &ReadView) -> NamespaceRecoveryView {
        NamespaceRecoveryView::capture(
            view,
            &TenantId("tenant".into()),
            &StateNamespaceId("business".into()),
        )
        .unwrap()
    }

    pub fn input(&self) -> ReviewInput<'_> {
        ReviewInput {
            expected_view: &self.expected_view,
            snapshot: &self.snapshot,
            acknowledged_window: &self.window,
            review: REVIEW,
        }
    }

    pub fn prepare(
        &self,
        inventory: &RetainedInventory,
        current: impl FnOnce() -> Result<(), StoreError>,
    ) -> Result<PreparedReview, StoreError> {
        let view = self.store.snapshot().unwrap();
        let observed = self.observed(&view);
        prepare_selected(&view, &observed, inventory, self.input(), current)
    }

    pub fn accept(&self) {
        let prepared = self
            .prepare(&RetainedInventory::default(), || Ok(()))
            .unwrap();
        self.store.apply(prepared.batch).unwrap();
    }

    pub fn replace(&self, key: RowKey, value: Option<Vec<u8>>) {
        self.store
            .apply(AtomicBatch {
                expectations: vec![],
                mutations: vec![RowMutation { key, value }],
            })
            .unwrap();
    }

    pub fn guard(&self) -> RecoveryGuard {
        RecoveryGuard::capture(&self.store.snapshot().unwrap())
            .unwrap()
            .unwrap()
    }
}
