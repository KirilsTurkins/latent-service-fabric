import type * as Contract from '../generated/interfaces/examples-typescript-fetch-api.js';

type HeapSnapshot = Readonly<{
    gcUsedBytes: number; gcUnusedBytes: number; gcAdminBytes: number; gcDecommittedBytes: number;
    gcChunkBytes: number; nurseryCapacityBytes: number; engineMallocBytes: number; engineNonHeapBytes: number;
    linearBytes: number; cStackCapacityBytes: number; cStackFrameDepthBytes: number;
}>;
declare function __lsfMeasureEngineHeap(): HeapSnapshot;

// Keep the transitive capture reachable across an actual pending reaction.
export const api: typeof Contract = {
    async run(mode, _url) {
        const before = __lsfMeasureEngineHeap();
        if (mode === 0) return JSON.stringify({ before });
        if (mode !== 1) throw Error("unknown heap observation");
        const buffer = new Uint8Array(4 * 1024 * 1024);
        for (let offset = 0; offset < buffer.length; offset += 4096) buffer[offset] = 7;
        const records = Array.from({ length: 8192 }, (_, index) => ({ index, label: "item-" + index }));
        let finish!: () => void;
        const pending = new Promise<void>(resolve => { finish = resolve; });
        const result = pending.then(() => buffer[4096] + records[8191].index);
        const held = __lsfMeasureEngineHeap();
        finish();
        const value = await result;
        return JSON.stringify({ before, held, value });
    },
};
