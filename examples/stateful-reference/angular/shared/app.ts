import {isPlatformBrowser} from '@angular/common';
import {Component, InjectionToken, PLATFORM_ID, TransferState, inject, makeStateKey, signal} from '@angular/core';
import {DraftClient, DraftViewConflict} from './transaction-client.js';

export interface DraftView {
  draftId: string;
  revision: string;
  units: number;
  namespaceView: string;
  keyVersion?: string;
}
export interface Page {
  heading: string;
  draftId?: string;
  draft?: DraftView;
  error?: string;
  routes: {command: string; query: string; result: string};
}
const PAGE_KEY = makeStateKey<Page>('lsf-order-draft-page');
export const PAGE = new InjectionToken<Page>('order-draft-page', {
  providedIn: 'root', factory: () => inject(TransferState).get(PAGE_KEY, {
    heading: 'Order draft unavailable', error: 'The current read could not be authorized.',
    routes: {command: '/draft/edit', query: '/draft/query', result: '/draft/result'},
  }),
});

@Component({
  selector: 'lsf-order-draft', standalone: true,
  template: `<header><h1>{{page.heading}}</h1><p>One draft, one original command.</p></header>
  <main>
    @if (draft(); as value) {
      <section aria-labelledby="draft-heading"><h2 id="draft-heading">Draft {{value.draftId}}</h2>
      <p id="draft-revision">Revision {{value.revision}}</p><p id="draft-units">Units {{value.units}}</p></section>
      <form (submit)="submit($event)">
        <label for="units">Units</label><input id="units" type="number" min="0" max="10000" [value]="chosenUnits()" (input)="chooseUnits($event)" [disabled]="busy()">
        <label><input id="reject-edit" type="checkbox" [checked]="rejectEdit()" (change)="chooseRejection($event)" [disabled]="busy()">Reject this edit</label>
        <button id="submit-draft" type="submit" [disabled]="busy() || originalRetained()">Save draft</button>
      </form>
    }
    <p id="command-status" role="status" aria-live="polite">{{status()}}</p>
    <p id="application-message" role="alert">{{message()}}</p>
    <p id="effect-status" aria-live="polite">
      {{effectCount()}} original effects
      @if (effectStates().length) {
        <span id="effect-dispositions">&ngsp;{{effectStates().join(', ')}}</span>
      }
    </p>
    <p>Provider acknowledgement does not mean consumer processing.</p>
    <div>
      <button id="recover-draft" type="button" (click)="recover()" [disabled]="busy() || !originalRetained()">Recover original command</button>
      <button id="query-draft" type="button" (click)="refresh()" [disabled]="busy()">Read current draft</button>
      <button id="check-effects" type="button" (click)="refreshEffects()" [disabled]="busy() || !originalRetained() || effectIds().length === 0">Check effect status</button>
      <button id="retry-aborted-draft" type="button" (click)="retryAborted()" [disabled]="busy() || !canRetryAborted()">Retry proven abort</button>
      <button id="finish-original-draft" type="button" (click)="finishOriginal()" [disabled]="busy() || !terminal()">Start another edit</button>
    </div>
  </main>`,
})
export class App {
  readonly page = inject(PAGE);
  readonly draft = signal<DraftView | undefined>(this.page.draft);
  readonly chosenUnits = signal(this.page.draft?.units ?? 0);
  readonly rejectEdit = signal(false);
  readonly busy = signal(false);
  readonly originalRetained = signal(false);
  readonly status = signal('idle');
  readonly message = signal(this.page.error ?? '');
  readonly effectCount = signal(0);
  readonly effectIds = signal<string[]>([]);
  readonly effectStates = signal<string[]>([]);
  private readonly client: DraftClient | undefined;

  constructor() {
    inject(TransferState).set(PAGE_KEY, this.page);
    if (isPlatformBrowser(inject(PLATFORM_ID))) {
      const draftId = this.page.draftId ?? this.page.draft?.draftId;
      let recovery: {draftId: string; storage: Storage} | undefined;
      try {
        if (draftId) recovery = {draftId, storage: globalThis.sessionStorage};
      } catch { /* A browser may disable tab storage. */ }
      this.client = new DraftClient(this.page.routes, {initialView: this.page.draft, recovery});
      this.originalRetained.set(this.client.pending !== undefined);
      this.status.set(this.client.status);
    }
  }
  terminal() { return this.client?.canFinishOriginal() ?? false; }
  canRetryAborted() { return this.client?.canRetryAborted() ?? false; }
  chooseUnits(event: Event) {
    const value = Number((event.target as HTMLInputElement).value);
    if (Number.isInteger(value) && value >= 0 && value <= 10000) this.chosenUnits.set(value);
  }
  chooseRejection(event: Event) { this.rejectEdit.set((event.target as HTMLInputElement).checked); }
  private update(result: {disposition: string; value?: DraftView | {error: string}; effectIds?: string[]}) {
    if (result.value && 'error' in result.value) this.message.set(result.value.error);
    else if (result.value) { this.draft.set(result.value); this.message.set(''); }
    if (result.disposition !== 'query') {
      this.status.set(result.disposition);
      this.effectIds.set(result.effectIds ?? []); this.effectCount.set(this.effectIds().length);
      this.effectStates.set(this.effectIds().map(() => 'not checked'));
    }
  }
  private async run(action: (client: DraftClient) => Promise<void>, unavailable?: string) {
    if (!this.client || this.busy()) return;
    this.busy.set(true); this.message.set('');
    try { await action(this.client); }
    catch (error) {
      this.status.set(this.client.status);
      if (this.client.status === 'permission-denied') {
        this.draft.set(undefined); this.effectIds.set([]); this.effectStates.set([]); this.effectCount.set(0);
        this.message.set('Current access was refused.');
      } else if (error instanceof DraftViewConflict) {
        this.message.set('The current node cannot read the requested draft version. Recover any original command before loading a fresh draft.');
      } else if (this.client.status === 'retention-expired') {
        this.message.set('The original command is outside its recovery window. Its outcome cannot be recovered here.');
      } else this.message.set(unavailable ?? (this.client.pending && !['committed', 'rejected'].includes(this.client.status)
        ? 'The response is unavailable. Recover the original command before another edit.'
        : 'The current draft could not be read.'));
    } finally {
      this.originalRetained.set(this.client.pending !== undefined); this.busy.set(false);
    }
  }
  async submit(event: Event) {
    event.preventDefault();
    const current = this.draft();
    if (!current) return;
    await this.run(async client => {
      // Preserve both observations from this screen through the original edit.
      const expectedState = current.keyVersion === undefined ? '"absent"' : '"' + current.keyVersion + '"';
      client.prepare(current.draftId, current.revision, this.chosenUnits(), this.rejectEdit(), expectedState);
      this.originalRetained.set(true); this.status.set('pending');
      const result = await client.submit(); this.update(result);
      if (result.disposition === 'committed') this.update(await client.query(current.draftId));
    });
  }
  async recover() {
    await this.run(async client => {
      const result = await client.recover();
      if (result.disposition !== 'committed') {
        this.update(result);
        return;
      }
      this.update({disposition: result.disposition, effectIds: result.effectIds});
      if (client.pending) this.update(await client.query(client.pending.draftId));
    });
  }
  async refresh() {
    const id = this.draft()?.draftId ?? this.page.draftId;
    if (!id) return;
    await this.run(async client => this.update(await client.query(id)));
  }
  async refreshEffects() {
    await this.run(async client => {
      const states: string[] = [];
      for (const id of this.effectIds()) states.push((await client.effectStatus(id)).disposition);
      this.effectStates.set(states);
    }, 'Effect status is unavailable.');
  }
  async retryAborted() {
    await this.run(async client => {
      const result = await client.retryAborted();
      this.update(result);
      if (result.disposition === 'committed' && client.pending)
        this.update(await client.query(client.pending.draftId));
    });
  }
  finishOriginal() {
    if (!this.client || this.busy() || !this.terminal()) return;
    this.client.finishOriginal(); this.originalRetained.set(false); this.status.set('idle');
    this.effectIds.set([]); this.effectStates.set([]); this.effectCount.set(0);
  }
}
