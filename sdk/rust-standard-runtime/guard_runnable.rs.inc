    /// Only a published runnable child can benefit from a synchronization turn.
    /// The caller releases this registry borrow before entering the engine.
    pub(crate) fn can_schedule_child(&self) -> bool {
        self.records.iter().flatten().any(|row| matches!(row.phase, Phase::Ready | Phase::Running))
    }

