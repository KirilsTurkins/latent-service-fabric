//! Read the original retention ledger through the selected namespace view.
use latent_state::{
    embedded::{ReadView, StoreError},
    namespace::NamespaceRecord,
    reservation::{namespace_ledger_key, NamespaceLedger, QUOTA_BYTES},
};
use serde_json::{json, Value};

pub(super) fn inspect(view: &ReadView, namespace: &NamespaceRecord) -> Result<Value, StoreError> {
    let key = namespace_ledger_key(
        &namespace.tenant,
        &namespace.id,
        namespace.version.incarnation,
    )?;
    let bytes = view.get_bounded(&key, QUOTA_BYTES)?;
    describe(namespace, bytes.as_deref())
}

fn describe(namespace: &NamespaceRecord, bytes: Option<&[u8]>) -> Result<Value, StoreError> {
    let Some(bytes) = bytes else {
        if namespace.pins.retained_results != 0 || namespace.pins.unresolved_effects != 0 {
            return Err(StoreError::Corrupt);
        }
        return Ok(json!({"status":"not-recorded"}));
    };
    let ledger = NamespaceLedger::decode(bytes)?;
    ledger.check(namespace)?;
    let Some(used) = ledger.charges() else {
        return Ok(json!({"status":"legacy-unaccounted"}));
    };
    let quota = namespace.quota;
    Ok(json!({
        "status":"accounted",
        "resultRows":charge(used.result_rows, quota.result_rows)?,
        "resultBytes":charge(used.result_bytes, quota.result_bytes)?,
        "effectRows":charge(used.effect_rows, quota.effect_rows)?,
        "effectBytes":charge(used.effect_bytes, quota.effect_bytes)?,
        "payloadBytes":charge(used.payload_bytes, quota.payload_bytes)?,
        "recoveryBytes":charge(used.recovery_bytes, quota.recovery_bytes)?,
        "reservedResultBytes":used.reserved_result_bytes,
    }))
}

fn charge(used: u64, limit: u64) -> Result<Value, StoreError> {
    let remaining = limit.checked_sub(used).ok_or(StoreError::Capacity)?;
    Ok(json!({"used":used, "limit":limit, "remaining":remaining}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use latent_core::{StateNamespaceId, TenantId};
    use latent_state::{namespace::NamespaceQuota, reservation::QUOTA_MAGIC};

    #[test]
    fn retained_capacity_distinguishes_unrecorded_legacy_full_and_invalid() {
        let mut namespace = NamespaceRecord::create(
            TenantId("examples".into()),
            StateNamespaceId("orders".into()),
            format!("sha256:{}", "a".repeat(64)),
            NamespaceQuota::default(),
        )
        .unwrap();
        assert_eq!(
            describe(&namespace, None).unwrap()["status"],
            "not-recorded"
        );
        namespace.pins.retained_results = 1;
        assert_eq!(describe(&namespace, None), Err(StoreError::Corrupt));
        let mut bytes = QUOTA_MAGIC.to_vec();
        for n in [1, 1000, 2, namespace.quota.effect_bytes, 42, 500, 300] {
            bytes.extend_from_slice(&n.to_le_bytes());
        }
        assert!(describe(&namespace, Some(&bytes)).is_err());
        bytes.resize(QUOTA_BYTES, 0);
        let value = describe(&namespace, Some(&bytes)).unwrap();
        assert_eq!(value["effectBytes"]["remaining"], 0);
        assert_eq!(value["resultBytes"]["used"], 1000);
        assert_eq!(value["reservedResultBytes"], 500);
        assert_eq!(value["recoveryBytes"]["used"], 300);
        namespace.quota.effect_bytes -= 1;
        assert_eq!(
            describe(&namespace, Some(&bytes)),
            Err(StoreError::Capacity)
        );
        namespace.quota.effect_bytes += 1;
        bytes[4] = 1;
        assert_eq!(
            describe(&namespace, Some(&bytes[..61])).unwrap()["status"],
            "legacy-unaccounted"
        );
    }
}
