impl exports::examples::callee::api::Guest for Capsule {
    async fn answer(mode: u32, text: String) -> u32 {
        fresh();
        if mode == 2 {
            return forward(&text).await;
        }
        if mode == 6 {
            for i in 0..250_000 {
                core::hint::black_box(i);
            }
        }
        digest(&text)
    }

    fn fail() -> Result<u32, String> {
        fresh();
        Err("expected-local-error".into())
    }

    fn trap() -> u32 {
        fresh();
        panic!("expected-local-trap")
    }
}
