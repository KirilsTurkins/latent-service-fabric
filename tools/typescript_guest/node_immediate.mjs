export function installImmediates(snapshotActive, target = globalThis) {
  const schedule = target.setTimeout, cancel = target.clearTimeout;
  const apply = Reflect.apply, Entries = WeakMap;
  const get = Function.prototype.call.bind(Entries.prototype.get);
  const put = Function.prototype.call.bind(Entries.prototype.set);
  const remove = Function.prototype.call.bind(Entries.prototype.delete);
  let entries, first, last, count = 0;

  class Immediate {
    hasRef() { return get(entries, this) !== undefined; }
    ref() { return this; }
    unref() {
      const error = new Error('Unreferenced background work is unavailable in this activation');
      error.code = 'ERR_LSF_UNSUPPORTED';
      throw error;
    }
  }

  function unlink(record) {
    if (record.prev) record.prev.next = record.next;
    else first = record.next;
    if (record.next) record.next.prev = record.prev;
    else last = record.prev;
    record.prev = record.next = undefined;
    record.ticket.owner = undefined;
    remove(entries, record.handle);
    --count;
  }

  function turn(ticket) {
    if (!ticket.owner) return;
    const record = first;
    if (ticket.owner !== record) {
      const pending = ticket.owner;
      pending.ticket = record.ticket;
      pending.ticket.owner = pending;
      record.ticket = ticket;
    }
    unlink(record);
    apply(record.callback, record.handle, record.args);
  }

  function setImmediate(callback, ...args) {
    if (typeof callback !== 'function') {
      const error = new TypeError('An immediate callback must be a function');
      error.code = 'ERR_INVALID_ARG_TYPE';
      throw error;
    }
    if (snapshotActive()) throw new TypeError('snapshot-time-immediate-unsupported');
    if (count >= 64 || args.length > 16) throw new RangeError('guest-immediate-limit');
    entries ??= new Entries();
    const handle = new Immediate();
    const ticket = {owner: undefined, id: undefined};
    const record = {handle, callback, args, ticket, prev: last, next: undefined};
    ticket.id = apply(schedule, target, [turn, 0, ticket]);
    ticket.owner = record;
    put(entries, handle, record);
    if (last) last.next = record;
    else first = record;
    last = record;
    ++count;
    return handle;
  }

  function clearImmediate(handle) {
    const record = entries && get(entries, handle);
    if (!record) return;
    apply(cancel, target, [record.ticket.id]);
    unlink(record);
  }

  for (const fn of [setImmediate, clearImmediate]) {
    Object.defineProperty(target, fn.name, {value: fn, writable: true, enumerable: true, configurable: true});
  }
}
