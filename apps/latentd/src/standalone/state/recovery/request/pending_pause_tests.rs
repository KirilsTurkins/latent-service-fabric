use super::NativeRecoveryRequest;
use serde_json::{json, Value};

fn input() -> Value {
    let mut view = vec![1; 67];
    view[..3].copy_from_slice(b"NV\x02");
    json!({
        "publication": format!("publication:sha256:{}", "a".repeat(64)),
        "request": {
            "action":"stage-migration",
            "file":{"root":std::env::temp_dir(),"name":"source.snapshot"},
            "expectedView":view,
            "operationId":"retain-legacy-effect",
            "checkpointDigest":format!("sha256:{}", "1".repeat(64)),
            "checkpointManifestDigest":format!("sha256:{}", "2".repeat(64)),
            "targetWriter":format!("publication:sha256:{}", "b".repeat(64)),
            "pendingPause":format!("sha256:{}", "3".repeat(64)),
        }
    })
}

fn decode(input: &Value) -> Result<Option<[u8; 32]>, latent_core::PlatformError> {
    Ok(
        NativeRecoveryRequest::decode(&serde_json::to_vec(input).unwrap())?
            .request
            .pending_pause(),
    )
}

#[test]
fn explicit_pause_requires_an_exact_receipt_and_a_separate_signed_writer() {
    for phase in ["stage-migration", "complete-migration"] {
        let mut selected = input();
        selected["request"]["action"] = json!(phase);
        assert_eq!(decode(&selected).unwrap(), Some([0x33; 32]));
        for invalid in [
            Value::Null,
            json!(true),
            json!("abc"),
            json!(format!("sha256:{}", "0".repeat(64))),
        ] {
            let mut other = selected.clone();
            other["request"]["pendingPause"] = invalid;
            assert!(decode(&other).is_err());
        }
        selected["request"]
            .as_object_mut()
            .unwrap()
            .remove("targetWriter");
        assert!(decode(&selected).is_err());
        selected["request"]
            .as_object_mut()
            .unwrap()
            .remove("pendingPause");
        assert_eq!(decode(&selected).unwrap(), None);
    }
}

#[test]
fn activation_accepts_the_same_pause_but_restored_work_cannot_opt_in() {
    let mut selected = input();
    let action = &mut selected["request"];
    action["action"] = json!("resume-migration");
    action["migrationExpectedView"] = action["expectedView"].clone();
    action["migrationOperationId"] = json!("rewrite");
    action.as_object_mut().unwrap().remove("targetWriter");
    assert_eq!(decode(&selected).unwrap(), Some([0x33; 32]));
    let digest = selected["request"]["pendingPause"].clone();
    selected["request"] = json!({"action":"resume-restored-migration", "operationId":"restore",
        "migrationOperationId":"rewrite", "file":selected["request"]["file"],
        "expectedView":selected["request"]["expectedView"], "snapshotDigest":digest,
        "manifestDigest":digest,"windowAcknowledgement":digest});
    assert_eq!(decode(&selected).unwrap(), None);
    selected["request"]["pendingPause"] = digest;
    assert!(decode(&selected).is_err());
}
