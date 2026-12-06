// Implement the infallible WASI interfaces only for the explicitly selected profile.
impl clocks::wall_clock::Guest for ClosedRuntime {
    fn now() -> clocks::wall_clock::Datetime {
        let millis = latent::clock::wall::now_unix_millis();
        clocks::wall_clock::Datetime {
            seconds: millis / 1_000,
            nanoseconds: ((millis % 1_000) * 1_000_000) as u32,
        }
    }

    fn resolution() -> clocks::wall_clock::Datetime {
        clocks::wall_clock::Datetime {
            seconds: 0,
            nanoseconds: 1_000_000,
        }
    }
}

impl random::random::Guest for ClosedRuntime {
    fn get_random_bytes(len: u64) -> Vec<u8> {
        if len == 0 {
            return Vec::new();
        }
        let count = u32::try_from(len).expect("entropy request exceeds the platform length type");
        // Request the whole operation once. The broker owns both per-call and
        // per-activation limits and reserves the charged output before generating it.
        let bytes = latent::random::random::bytes(count).expect("secure entropy request refused");
        assert_eq!(bytes.len() as u64, len, "incomplete secure entropy response");
        bytes
    }

    fn get_random_u64() -> u64 {
        latent::random::random::u64_value().expect("secure entropy request refused")
    }
}
