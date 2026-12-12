var __create = Object.create;
var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __getProtoOf = Object.getPrototypeOf;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __commonJS = (cb, mod) => function __require() {
  try {
    return mod || (0, cb[__getOwnPropNames(cb)[0]])((mod = { exports: {} }).exports, mod), mod.exports;
  } catch (e) {
    throw mod = 0, e;
  }
};
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toESM = (mod, isNodeMode, target) => (target = mod != null ? __create(__getProtoOf(mod)) : {}, __copyProps(
  // If the importer is in node compatibility mode or this is not an ESM
  // file that has been converted to a CommonJS file using a Babel-
  // compatible transform (i.e. "__esModule" has not been set), then set
  // "default" to the CommonJS "module.exports" for node compatibility.
  isNodeMode || !mod || !mod.__esModule ? __defProp(target, "default", { value: mod, enumerable: true }) : target,
  mod
));

// src/primordials.js
var require_primordials = __commonJS({
  "src/primordials.js"(exports, module) {
    "use strict";
    var primordials = { __proto__: null };
    var {
      defineProperty: ReflectDefineProperty,
      getOwnPropertyDescriptor: ReflectGetOwnPropertyDescriptor,
      ownKeys: ReflectOwnKeys
    } = Reflect;
    var { apply, bind, call } = Function.prototype;
    var uncurryThis = bind.bind(call);
    primordials.uncurryThis = uncurryThis;
    var applyBind = bind.bind(apply);
    primordials.applyBind = applyBind;
    var varargsMethods = [
      // 'ArrayPrototypeConcat' is omitted, because it performs the spread
      // on its own for arrays and array-likes with a truthy
      // @@isConcatSpreadable symbol property.
      "ArrayOf",
      "ArrayPrototypePush",
      "ArrayPrototypeUnshift",
      // 'FunctionPrototypeCall' is omitted, since there's 'ReflectApply'
      // and 'FunctionPrototypeApply'.
      "MathHypot",
      "MathMax",
      "MathMin",
      "StringFromCharCode",
      "StringFromCodePoint",
      "StringPrototypeConcat",
      "TypedArrayOf"
    ];
    function getNewKey(key) {
      return typeof key === "symbol" ? `Symbol${key.description[7].toUpperCase()}${key.description.slice(8)}` : `${key[0].toUpperCase()}${key.slice(1)}`;
    }
    function copyAccessor(dest, prefix, key, { enumerable, get, set }) {
      ReflectDefineProperty(dest, `${prefix}Get${key}`, {
        __proto__: null,
        value: uncurryThis(get),
        enumerable
      });
      if (set !== void 0) {
        ReflectDefineProperty(dest, `${prefix}Set${key}`, {
          __proto__: null,
          value: uncurryThis(set),
          enumerable
        });
      }
    }
    function copyPropsRenamed(src, dest, prefix) {
      for (const key of ReflectOwnKeys(src)) {
        const newKey = getNewKey(key);
        const desc = ReflectGetOwnPropertyDescriptor(src, key);
        if ("get" in desc) {
          copyAccessor(dest, prefix, newKey, desc);
        } else {
          const name = `${prefix}${newKey}`;
          ReflectDefineProperty(dest, name, { __proto__: null, ...desc });
          if (varargsMethods.includes(name)) {
            ReflectDefineProperty(dest, `${name}Apply`, {
              __proto__: null,
              // `src` is bound as the `this` so that the static `this` points
              // to the object it was defined on,
              // e.g.: `ArrayOfApply` gets a `this` of `Array`:
              value: applyBind(desc.value, src)
            });
          }
        }
      }
    }
    function copyPropsRenamedBound(src, dest, prefix) {
      for (const key of ReflectOwnKeys(src)) {
        const newKey = getNewKey(key);
        const desc = ReflectGetOwnPropertyDescriptor(src, key);
        if ("get" in desc) {
          copyAccessor(dest, prefix, newKey, desc);
        } else {
          const { value } = desc;
          if (typeof value === "function") {
            desc.value = value.bind(src);
          }
          const name = `${prefix}${newKey}`;
          ReflectDefineProperty(dest, name, { __proto__: null, ...desc });
        }
      }
    }
    function copyPrototype(src, dest, prefix) {
      for (const key of ReflectOwnKeys(src)) {
        const newKey = getNewKey(key);
        const desc = ReflectGetOwnPropertyDescriptor(src, key);
        if ("get" in desc) {
          copyAccessor(dest, prefix, newKey, desc);
        } else {
          const { value } = desc;
          if (typeof value === "function") {
            desc.value = uncurryThis(value);
          }
          const name = `${prefix}${newKey}`;
          ReflectDefineProperty(dest, name, { __proto__: null, ...desc });
          if (varargsMethods.includes(name)) {
            ReflectDefineProperty(dest, `${name}Apply`, {
              __proto__: null,
              value: applyBind(value)
            });
          }
        }
      }
    }
    [
      "Proxy",
      "globalThis"
    ].forEach((name) => {
      primordials[name] = globalThis[name];
    });
    [
      decodeURI,
      decodeURIComponent,
      encodeURI,
      encodeURIComponent
    ].forEach((fn) => {
      primordials[fn.name] = fn;
    });
    [
      escape,
      unescape
    ].forEach((fn) => {
      primordials[fn.name] = fn;
    });
    [
      "Atomics",
      "JSON",
      "Math",
      "Proxy",
      "Reflect"
    ].forEach((name) => {
      if (globalThis[name] !== void 0) copyPropsRenamed(globalThis[name], primordials, name);
    });
    [
      "AggregateError",
      "Array",
      "ArrayBuffer",
      "BigInt",
      "BigInt64Array",
      "BigUint64Array",
      "Boolean",
      "DataView",
      "Date",
      "Error",
      "EvalError",
      "FinalizationRegistry",
      "Float16Array",
      "Float32Array",
      "Float64Array",
      "Function",
      "Int16Array",
      "Int32Array",
      "Int8Array",
      // 'Iterator',
      "Map",
      "Number",
      "Object",
      "RangeError",
      "ReferenceError",
      "RegExp",
      "Set",
      "String",
      "Symbol",
      "SyntaxError",
      "TypeError",
      "URIError",
      "Uint16Array",
      "Uint32Array",
      "Uint8Array",
      "Uint8ClampedArray",
      "WeakMap",
      "WeakRef",
      "WeakSet"
    ].forEach((name) => {
      const original = globalThis[name];
      if (original) {
        primordials[name] = original;
        copyPropsRenamed(original, primordials, name);
        copyPrototype(original.prototype, primordials, `${name}Prototype`);
      }
    });
    [
      // Refs: https://tc39.es/ecma-262/#sec-promise.all
      "Promise"
    ].forEach((name) => {
      const original = globalThis[name];
      primordials[name] = original;
      copyPropsRenamedBound(original, primordials, name);
      copyPrototype(original.prototype, primordials, `${name}Prototype`);
    });
    [
      // Refs: https://tc39.es/ecma262/#sec-%typedarray%-intrinsic-object
      { name: "TypedArray", original: Reflect.getPrototypeOf(Uint8Array) }
    ].forEach(({ name, original }) => {
      primordials[name] = original;
      copyPrototype(original, primordials, name);
      copyPrototype(original.prototype, primordials, `${name}Prototype`);
    });
    [
      {
        name: "ArrayIteratorPrototype",
        original: Reflect.getPrototypeOf(Array.prototype[Symbol.iterator]())
      },
      {
        name: "AsyncFunctionPrototype",
        original: Reflect.getPrototypeOf(async function() {
        })
      },
      {
        name: "AsyncGeneratorFunctionPrototype",
        original: Reflect.getPrototypeOf(async function* () {
        })
      },
      {
        name: "AsyncIteratorPrototype",
        original: Reflect.getPrototypeOf(Reflect.getPrototypeOf(async function* () {
        }).prototype)
      },
      {
        name: "GeneratorFunctionPrototype",
        original: Reflect.getPrototypeOf(function* () {
        })
      },
      // {
      //   name: 'IteratorHelperPrototype',
      //   original: Reflect.getPrototypeOf(primordials.IteratorPrototypeDrop({ __proto__: null }, null)),
      // },
      {
        name: "MapIteratorPrototype",
        original: Reflect.getPrototypeOf(new primordials.Map()[Symbol.iterator]())
      },
      {
        name: "RegExpStringIteratorPrototype",
        original: Reflect.getPrototypeOf(primordials.RegExp.prototype[Symbol.matchAll]())
      },
      {
        name: "SetIteratorPrototype",
        original: Reflect.getPrototypeOf(new primordials.Set()[Symbol.iterator]())
      },
      {
        name: "StringIteratorPrototype",
        original: Reflect.getPrototypeOf(String.prototype[Symbol.iterator]())
      }
      // {
      //   name: 'WrapForValidIteratorPrototype',
      //   original: Reflect.getPrototypeOf(primordials.IteratorFrom({ __proto__: null })),
      // },
    ].forEach(({ name, original }) => {
      primordials[name] = original;
      copyPrototype(original, primordials, name);
    });
    var {
      // Array: ArrayConstructor,
      ArrayPrototypeForEach,
      // ArrayPrototypeMap,
      ArrayPrototypePushApply,
      ArrayPrototypeSlice,
      FinalizationRegistry,
      FunctionPrototypeCall,
      Map,
      // ObjectDefineProperties,
      // ObjectDefineProperty,
      ObjectFreeze,
      ObjectSetPrototypeOf,
      // Promise,
      // PromisePrototypeThen,
      // PromiseResolve,
      // ReflectApply,
      // ReflectConstruct,
      // ReflectGet,
      // ReflectSet,
      RegExp,
      // RegExpPrototype,
      // RegExpPrototypeExec,
      // RegExpPrototypeGetDotAll,
      // RegExpPrototypeGetFlags,
      // RegExpPrototypeGetGlobal,
      // RegExpPrototypeGetHasIndices,
      // RegExpPrototypeGetIgnoreCase,
      // RegExpPrototypeGetMultiline,
      // RegExpPrototypeGetSource,
      // RegExpPrototypeGetSticky,
      // RegExpPrototypeGetUnicode,
      Set,
      SymbolIterator,
      // SymbolMatch,
      // SymbolMatchAll,
      // SymbolReplace,
      // SymbolSearch,
      // SymbolSpecies,
      // SymbolSplit,
      WeakMap,
      WeakRef,
      WeakSet: WeakSet2
    } = primordials;
    var createSafeIterator = (factory, next) => {
      class SafeIterator {
        constructor(iterable) {
          this._iterator = factory(iterable);
        }
        next() {
          return next(this._iterator);
        }
        [SymbolIterator]() {
          return this;
        }
      }
      ObjectSetPrototypeOf(SafeIterator.prototype, null);
      ObjectFreeze(SafeIterator.prototype);
      ObjectFreeze(SafeIterator);
      return SafeIterator;
    };
    primordials.SafeArrayIterator = createSafeIterator(
      primordials.ArrayPrototypeSymbolIterator,
      primordials.ArrayIteratorPrototypeNext
    );
    primordials.SafeStringIterator = createSafeIterator(
      primordials.StringPrototypeSymbolIterator,
      primordials.StringIteratorPrototypeNext
    );
    var copyProps = (src, dest) => {
      ArrayPrototypeForEach(ReflectOwnKeys(src), (key) => {
        if (!ReflectGetOwnPropertyDescriptor(dest, key)) {
          ReflectDefineProperty(
            dest,
            key,
            { __proto__: null, ...ReflectGetOwnPropertyDescriptor(src, key) }
          );
        }
      });
    };
    var makeSafe = (unsafe, safe, next) => {
      if (next) {
        const dummy = new unsafe();
        ArrayPrototypeForEach(ReflectOwnKeys(unsafe.prototype), (key) => {
          if (!ReflectGetOwnPropertyDescriptor(safe.prototype, key)) {
            const desc = ReflectGetOwnPropertyDescriptor(unsafe.prototype, key);
            if (typeof desc.value === "function" && desc.value.length === 0 && FunctionPrototypeCall(desc.value, dummy)?.next === next) {
              const createIterator = uncurryThis(desc.value);
              const SafeIterator = createSafeIterator(createIterator, next);
              desc.value = function() {
                return new SafeIterator(this);
              };
            }
            ReflectDefineProperty(safe.prototype, key, { __proto__: null, ...desc });
          }
        });
      } else {
        copyProps(unsafe.prototype, safe.prototype);
      }
      copyProps(unsafe, safe);
      ObjectSetPrototypeOf(safe.prototype, null);
      ObjectFreeze(safe.prototype);
      ObjectFreeze(safe);
      return safe;
    };
    primordials.makeSafe = makeSafe;
    primordials.SafeMap = makeSafe(
      Map,
      class SafeMap extends Map {
      },
      primordials.MapIteratorPrototypeNext
    );
    primordials.SafeWeakMap = makeSafe(
      WeakMap,
      class SafeWeakMap extends WeakMap {
      }
    );
    primordials.SafeSet = makeSafe(
      Set,
      class SafeSet extends Set {
      },
      primordials.SetIteratorPrototypeNext
    );
    primordials.SafeWeakSet = makeSafe(
      WeakSet2,
      class SafeWeakSet extends WeakSet2 {
      }
    );
    if (FinalizationRegistry) primordials.SafeFinalizationRegistry = makeSafe(
      FinalizationRegistry,
      class SafeFinalizationRegistry extends FinalizationRegistry {
      }
    );
    if (WeakRef) primordials.SafeWeakRef = makeSafe(
      WeakRef,
      class SafeWeakRef extends WeakRef {
      }
    );
    primordials.internalBinding = (mod) => {
      if (mod === "config") {
        return {
          hasIntl: false
        };
      }
      throw new Error(`unknown module: "${mod}"`);
    };
    primordials._stringPrototypeReplaceAll = (obj, str, newStr) => {
      if (Object.prototype.toString.call(str).toLowerCase() === "[object regexp]") {
        return obj.replace(str, newStr);
      }
      return obj.replace(new RegExp(str, "g"), newStr);
    };
    primordials.SafeArrayPrototypePushApply = (arr, items) => {
      let end = 65536;
      if (end < items.length) {
        let start = 0;
        do {
          ArrayPrototypePushApply(arr, ArrayPrototypeSlice(items, start, start = end));
          end += 65536;
        } while (end < items.length);
        items = ArrayPrototypeSlice(items, start);
      }
      return ArrayPrototypePushApply(arr, items);
    };
    primordials.StringPrototypeReplaceAll = primordials.StringPrototypeReplaceAll || primordials._stringPrototypeReplaceAll;
    ObjectSetPrototypeOf(primordials, null);
    ObjectFreeze(primordials);
    module.exports = primordials;
  }
});

// src/proxy.js
var require_proxy = __commonJS({
  "src/proxy.js"(exports, module) {
    "use strict";
    var primordials = require_primordials();
    var {
      Proxy: Proxy2,
      ProxyRevocable,
      SafeWeakMap
    } = primordials;
    var ALL_PROXIES = new SafeWeakMap();
    var Prxy = class {
      constructor(target, handler) {
        const p = new Proxy2(target, handler);
        ALL_PROXIES.set(p, [target, handler]);
        return p;
      }
      static getProxyDetails(obj, getFullProxy = true) {
        const deets = ALL_PROXIES.get(obj);
        if (!deets) {
          return void 0;
        }
        if (getFullProxy) {
          return deets;
        }
        return deets[0];
      }
      static revocable(target, handler) {
        const p = ProxyRevocable(target, handler);
        ALL_PROXIES.set(p.proxy, [target, handler]);
        const revoke = p.revoke;
        p.revoke = () => {
          ALL_PROXIES.set(p.proxy, [null, null]);
          revoke();
        };
        return p;
      }
    };
    module.exports = {
      getProxyDetails: Prxy.getProxyDetails.bind(Prxy),
      Proxy: Prxy
    };
  }
});

// src/util.js
var require_util = __commonJS({
  "src/util.js"(exports, module) {
    "use strict";
    var primordials = require_primordials();
    var {
      BigInt,
      Error: Error2,
      NumberParseInt,
      ObjectEntries,
      ObjectGetOwnPropertyDescriptor,
      ObjectGetOwnPropertyDescriptors,
      ObjectGetOwnPropertySymbols,
      ObjectPrototypeToString,
      Symbol: Symbol2
    } = primordials;
    var prxy = require_proxy();
    var ALL_PROPERTIES = 0;
    var ONLY_ENUMERABLE = 2;
    var kPending = Symbol2("kPending");
    var kRejected = Symbol2("kRejected");
    function getOwnNonIndexProperties(a, filter = ONLY_ENUMERABLE) {
      const desc = ObjectGetOwnPropertyDescriptors(a);
      const ret = [];
      for (const [k, v] of ObjectEntries(desc)) {
        if (!/^(0|[1-9][0-9]*)$/.test(k) || NumberParseInt(k, 10) >= 2 ** 32 - 1) {
          if (filter === ONLY_ENUMERABLE && !v.enumerable) {
            continue;
          }
          ret.push(k);
        }
      }
      for (const s of ObjectGetOwnPropertySymbols(a)) {
        const v = ObjectGetOwnPropertyDescriptor(a, s);
        if (filter === ONLY_ENUMERABLE && !v.enumerable) {
          continue;
        }
        ret.push(s);
      }
      return ret;
    }
    module.exports = {
      constants: {
        kPending,
        kRejected,
        ALL_PROPERTIES,
        ONLY_ENUMERABLE
      },
      getOwnNonIndexProperties,
      getPromiseDetails() {
        throw new TypeError("ERR_LSF_INSPECT_PROMISE_STATE");
      },
      getProxyDetails: prxy.getProxyDetails,
      Proxy: prxy.Proxy,
      previewEntries(val) {
        throw new TypeError("ERR_LSF_INSPECT_ITERATOR_STATE");
      },
      getConstructorName(val) {
        if (!val || typeof val !== "object") {
          throw new Error2("Invalid object");
        }
        if (val.constructor?.name) {
          return val.constructor.name;
        }
        const str = ObjectPrototypeToString(val);
        const m = str.match(/^\[object ([^\]]+)\]/);
        if (m) {
          return m[1];
        }
        return "Object";
      },
      getExternalValue() {
        return BigInt(0);
      }
    };
  }
});

// src/internal/util.js
var require_util2 = __commonJS({
  "src/internal/util.js"(exports, module) {
    "use strict";
    var primordials = require_primordials();
    var {
      ArrayPrototypeJoin,
      Error: Error2,
      ErrorIsError,
      FunctionPrototypeSymbolHasInstance,
      StringPrototypeReplace,
      SymbolFor
    } = primordials;
    var colorRegExp = /\u001b\[\d\d?m/g;
    module.exports = {
      customInspectSymbol: SymbolFor("nodejs.util.inspect.custom"),
      isError(e) {
        return ErrorIsError?.(e) || FunctionPrototypeSymbolHasInstance(Error2, e);
      },
      join: ArrayPrototypeJoin,
      removeColors(str) {
        return StringPrototypeReplace(str, colorRegExp, "");
      }
    };
  }
});

// src/internal/assert.js
var require_assert = __commonJS({
  "src/internal/assert.js"(exports, module) {
    "use strict";
    var error;
    function lazyError() {
      return error = error != null ? error : require_errors().codes.ERR_INTERNAL_ASSERTION;
    }
    function assert(value, message) {
      if (!value) {
        const ERR_INTERNAL_ASSERTION = lazyError();
        throw new ERR_INTERNAL_ASSERTION(message);
      }
    }
    function fail(message) {
      const ERR_INTERNAL_ASSERTION = lazyError();
      throw new ERR_INTERNAL_ASSERTION(message);
    }
    assert.fail = fail;
    module.exports = assert;
  }
});

// src/internal/errors.js
var require_errors = __commonJS({
  "src/internal/errors.js"(exports, module) {
    "use strict";
    var primordials = require_primordials();
    var {
      // AggregateError,
      ArrayIsArray,
      // ArrayPrototypeFilter,
      ArrayPrototypeIncludes,
      ArrayPrototypeIndexOf,
      ArrayPrototypeJoin,
      // ArrayPrototypeMap,
      ArrayPrototypePush,
      ArrayPrototypeSlice,
      ArrayPrototypeSplice,
      // ArrayPrototypeUnshift,
      Error: Error2,
      ErrorCaptureStackTrace,
      // ErrorPrototypeToString,
      JSONStringify,
      // MapPrototypeGet,
      // MathAbs,
      // MathMax,
      // Number,
      // NumberIsInteger,
      // ObjectAssign,
      // ObjectDefineProperties,
      ObjectDefineProperty,
      // ObjectGetOwnPropertyDescriptor,
      // ObjectIsExtensible,
      // ObjectKeys,
      // ObjectPrototypeHasOwnProperty,
      // RangeError,
      ReflectApply,
      RegExpPrototypeExec,
      // SafeArrayIterator,
      SafeMap,
      SafeWeakMap,
      String: String2,
      StringPrototypeEndsWith,
      StringPrototypeIncludes,
      StringPrototypeIndexOf,
      StringPrototypeSlice,
      // StringPrototypeSplit,
      // StringPrototypeStartsWith,
      StringPrototypeToLowerCase,
      Symbol: Symbol2,
      // SymbolFor,
      // SyntaxError,
      // TextEncoder,
      TypeError: TypeError2
      // URIError,
    } = primordials;
    var kIsNodeError = Symbol2("kIsNodeError");
    var messages = new SafeMap();
    var codes = {};
    var classRegExp = /^[A-Z][a-zA-Z0-9]*$/;
    var kTypes = [
      "string",
      "function",
      "number",
      "object",
      // Accept 'Function' and 'Object' as alternative to the lower cased version.
      "Function",
      "Object",
      "boolean",
      "bigint",
      "symbol"
    ];
    var overrideStackTrace = new SafeWeakMap();
    var assert = require_assert();
    var internalUtilInspect = null;
    function lazyInternalUtilInspect() {
      internalUtilInspect = internalUtilInspect || require_inspect();
      return internalUtilInspect;
    }
    var HideStackFramesError = class extends Error2 {
    };
    function makeNodeErrorWithCode(Base, key) {
      class NodeError extends Base {
        code = key;
        constructor(...args) {
          super();
          ObjectDefineProperty(this, "message", {
            __proto__: null,
            value: getMessage(key, args, this),
            enumerable: false,
            writable: true,
            configurable: true
          });
        }
        // This is a workaround for wpt tests that expect that the error
        // constructor has a `name` property of the base class.
        // get ['constructor']() {
        //   return Base;
        // }
        // get [kIsNodeError]() {
        //   return true;
        // }
        toString() {
          return `${this.name} [${key}]: ${this.message}`;
        }
      }
      return NodeError;
    }
    function hideStackFrames(fn) {
      function wrappedFn(...args) {
        try {
          return ReflectApply(fn, this, args);
        } catch (error) {
          Error2.stackTraceLimit && ErrorCaptureStackTrace(error, wrappedFn);
          throw error;
        }
      }
      wrappedFn.withoutStackTrace = fn;
      return wrappedFn;
    }
    function E(sym, val, def) {
      messages.set(sym, val);
      const ErrClass = (
        // def === SystemError ?
        // makeSystemErrorWithCode(sym) :
        makeNodeErrorWithCode(def, sym)
      );
      codes[sym] = ErrClass;
    }
    function getMessage(key, args, self) {
      const msg = messages.get(key);
      if (typeof msg === "function") {
        assert(
          msg.length <= args.length,
          // Default options do not count.
          `Code: ${key}; The provided arguments length (${args.length}) does not match the required ones (${msg.length}).`
        );
        return ReflectApply(msg, self, args);
      }
    }
    var maxStack_ErrorName;
    var maxStack_ErrorMessage;
    function isStackOverflowError(err) {
      if (maxStack_ErrorMessage === void 0) {
        try {
          let overflowStack = function() {
            overflowStack();
          };
          overflowStack();
        } catch (err2) {
          maxStack_ErrorMessage = err2.message;
          maxStack_ErrorName = err2.name;
        }
      }
      return err && err.name === maxStack_ErrorName && err.message === maxStack_ErrorMessage;
    }
    var kEnhanceStackBeforeInspector = Symbol2("kEnhanceStackBeforeInspector");
    function determineSpecificType(value) {
      if (value === null) {
        return "null";
      } else if (value === void 0) {
        return "undefined";
      }
      const type = typeof value;
      switch (type) {
        case "bigint":
          return `type bigint (${value}n)`;
        case "number":
          if (value === 0) {
            return 1 / value === -Infinity ? "type number (-0)" : "type number (0)";
          } else if (value !== value) {
            return "type number (NaN)";
          } else if (value === Infinity) {
            return "type number (Infinity)";
          } else if (value === -Infinity) {
            return "type number (-Infinity)";
          }
          return `type number (${value})`;
        case "boolean":
          return value ? "type boolean (true)" : "type boolean (false)";
        case "symbol":
          return `type symbol (${String2(value)})`;
        case "function":
          return `function ${value.name}`;
        case "object":
          if (value.constructor && "name" in value.constructor) {
            return `an instance of ${value.constructor.name}`;
          }
          return `${lazyInternalUtilInspect().inspect(value, { depth: -1 })}`;
        case "string":
          value.length > 28 && (value = `${StringPrototypeSlice(value, 0, 25)}...`);
          if (StringPrototypeIndexOf(value, "'") === -1) {
            return `type string ('${value}')`;
          }
          return `type string (${JSONStringify(value)})`;
      }
    }
    function formatList(array, type = "and") {
      switch (array.length) {
        case 0:
          return "";
        case 1:
          return `${array[0]}`;
        case 2:
          return `${array[0]} ${type} ${array[1]}`;
        case 3:
          return `${array[0]}, ${array[1]}, ${type} ${array[2]}`;
        default:
          return `${ArrayPrototypeJoin(ArrayPrototypeSlice(array, 0, -1), ", ")}, ${type} ${array[array.length - 1]}`;
      }
    }
    module.exports = {
      // AbortError,
      // aggregateTwoErrors,
      // NodeAggregateError,
      codes,
      // ConnResetException,
      // DNSException,
      // This is exported only to facilitate testing.
      determineSpecificType,
      E,
      // ErrnoException,
      // ExceptionWithHostPort,
      // fatalExceptionStackEnhancers,
      formatList,
      // genericNodeError,
      getMessage,
      // hideInternalStackFrames,
      hideStackFrames,
      // inspectWithNoCustomRetry,
      // isErrorStackTraceLimitWritable,
      isStackOverflowError,
      kEnhanceStackBeforeInspector,
      kIsNodeError,
      // defaultPrepareStackTrace,
      // setInternalPrepareStackTrace,
      overrideStackTrace
      // prepareStackTraceCallback,
      // ErrorPrepareStackTrace,
      // setArrowMessage,
      // SystemError,
      // uvErrmapGet,
      // UVException,
      // UVExceptionWithHostPort,
    };
    E("ERR_INTERNAL_ASSERTION", (message) => {
      const suffix = "This is caused by either a bug in Node.js or incorrect usage of Node.js internals.\nPlease open an issue with this stack trace at https://github.com/nodejs/node/issues\n";
      return message === void 0 ? suffix : `${message}
${suffix}`;
    }, Error2);
    E(
      "ERR_INVALID_ARG_TYPE",
      (name, expected, actual) => {
        assert(typeof name === "string", "'name' must be a string");
        if (!ArrayIsArray(expected)) {
          expected = [expected];
        }
        let msg = "The ";
        if (StringPrototypeEndsWith(name, " argument")) {
          msg += `${name} `;
        } else {
          const type = StringPrototypeIncludes(name, ".") ? "property" : "argument";
          msg += `"${name}" ${type} `;
        }
        msg += "must be ";
        const types = [];
        const instances = [];
        const other = [];
        for (const value of expected) {
          assert(
            typeof value === "string",
            "All expected entries have to be of type string"
          );
          if (ArrayPrototypeIncludes(kTypes, value)) {
            ArrayPrototypePush(types, StringPrototypeToLowerCase(value));
          } else if (RegExpPrototypeExec(classRegExp, value) !== null) {
            ArrayPrototypePush(instances, value);
          } else {
            assert(
              value !== "object",
              'The value "object" should be written as "Object"'
            );
            ArrayPrototypePush(other, value);
          }
        }
        if (instances.length > 0) {
          const pos = ArrayPrototypeIndexOf(types, "object");
          if (pos !== -1) {
            ArrayPrototypeSplice(types, pos, 1);
            ArrayPrototypePush(instances, "Object");
          }
        }
        if (types.length > 0) {
          msg += `${types.length > 1 ? "one of type" : "of type"} ${formatList(types, "or")}`;
          if (instances.length > 0 || other.length > 0)
            msg += " or ";
        }
        if (instances.length > 0) {
          msg += `an instance of ${formatList(instances, "or")}`;
          if (other.length > 0)
            msg += " or ";
        }
        if (other.length > 0) {
          if (other.length > 1) {
            msg += `one of ${formatList(other, "or")}`;
          } else {
            if (StringPrototypeToLowerCase(other[0]) !== other[0])
              msg += "an ";
            msg += `${other[0]}`;
          }
        }
        msg += `. Received ${determineSpecificType(actual)}`;
        return msg;
      },
      TypeError2,
      HideStackFramesError
    );
  }
});

// src/internal/util/types.js
var require_types = __commonJS({
  "src/internal/util/types.js"(exports, module) {
    "use strict";
    var primordials = require_primordials();
    var {
      ArrayIsArray,
      BigInt,
      Boolean,
      DatePrototype,
      Error: Error2,
      FunctionPrototype,
      MapPrototypeHas,
      Number,
      ObjectDefineProperty,
      ObjectGetOwnPropertyDescriptor,
      ObjectGetPrototypeOf,
      ObjectIsFrozen,
      ObjectPrototype,
      SetPrototypeHas,
      String: String2,
      Symbol: Symbol2,
      SymbolToStringTag,
      globalThis: globalThis2
    } = primordials;
    var { getConstructorName } = require_util();
    (function() {
      if (typeof globalThis2 === "object") return;
      ObjectDefineProperty(ObjectPrototype, "__magic__", {
        get: function() {
          return this;
        },
        configurable: true
      });
      __magic__.globalThis = __magic__;
      delete ObjectPrototype.__magic__;
    })();
    function constructorNamed(val, ...name) {
      for (const n of name) {
        const typ = globalThis2[n];
        if (typ) {
          if (val instanceof typ) {
            return true;
          }
        }
      }
      while (val) {
        if (typeof val !== "object") {
          return false;
        }
        if (name.indexOf(getConstructorName(val)) >= 0) {
          return true;
        }
        val = ObjectGetPrototypeOf(val);
      }
      return false;
    }
    function checkBox(cls) {
      return (val) => {
        if (!constructorNamed(val, cls.name)) {
          return false;
        }
        try {
          cls.prototype.valueOf.call(val);
        } catch {
          return false;
        }
        return true;
      };
    }
    var isStringObject = checkBox(String2);
    var isNumberObject = checkBox(Number);
    var isBooleanObject = checkBox(Boolean);
    var isBigIntObject = checkBox(BigInt);
    var isSymbolObject = checkBox(Symbol2);
    module.exports = {
      isAsyncFunction(val) {
        return typeof val === "function" && FunctionPrototype.toString.call(val).startsWith("async");
      },
      isGeneratorFunction(val) {
        return typeof val === "function" && FunctionPrototype.toString.call(val).match(/^(async\s+)?function *\*/);
      },
      isAnyArrayBuffer(val) {
        return constructorNamed(val, "ArrayBuffer", "SharedArrayBuffer");
      },
      isArrayBuffer(val) {
        return constructorNamed(val, "ArrayBuffer");
      },
      isArgumentsObject(val) {
        const cond = val !== null && typeof val === "object" && !ArrayIsArray(val) && typeof val.length === "number" && val.length === (val.length | 0) && val.length >= 0;
        if (cond) {
          const prop = ObjectGetOwnPropertyDescriptor(val, "callee");
          return prop && !prop.enumerable;
        }
        return false;
      },
      isBoxedPrimitive(val) {
        return isNumberObject(val) || isStringObject(val) || isBooleanObject(val) || isBigIntObject(val) || isSymbolObject(val);
      },
      isDataView(val) {
        return constructorNamed(val, "DataView");
      },
      isExternal(val) {
        return typeof val === "object" && ObjectIsFrozen(val) && ObjectGetPrototypeOf(val) == null;
      },
      isMap(val) {
        if (!constructorNamed(val, "Map")) {
          return false;
        }
        try {
          MapPrototypeHas(val);
        } catch {
          return false;
        }
        return true;
      },
      isMapIterator(val) {
        return ObjectPrototype.toString.call(ObjectGetPrototypeOf(val)) === "[object Map Iterator]";
      },
      isModuleNamespaceObject(val) {
        try {
          return val && typeof val === "object" && val[SymbolToStringTag] === "Module";
        } catch {
          return false;
        }
      },
      isNativeError(val) {
        return val instanceof Error2 && constructorNamed(
          val,
          "Error",
          "EvalError",
          "RangeError",
          "ReferenceError",
          "SyntaxError",
          "TypeError",
          "URIError",
          "AggregateError"
        );
      },
      isPromise(val) {
        return constructorNamed(val, "Promise");
      },
      isSet(val) {
        if (!constructorNamed(val, "Set")) {
          return false;
        }
        try {
          SetPrototypeHas(val);
        } catch {
          return false;
        }
        return true;
      },
      isSetIterator(val) {
        return ObjectPrototype.toString.call(ObjectGetPrototypeOf(val)) === "[object Set Iterator]";
      },
      isWeakMap(val) {
        return constructorNamed(val, "WeakMap");
      },
      isWeakSet(val) {
        return constructorNamed(val, "WeakSet");
      },
      isRegExp(val) {
        return constructorNamed(val, "RegExp");
      },
      isDate(val) {
        if (constructorNamed(val, "Date")) {
          try {
            DatePrototype.getTime.call(val);
            return true;
          } catch {
          }
        }
        return false;
      },
      isTypedArray(val) {
        return constructorNamed(
          val,
          "Int8Array",
          "Uint8Array",
          "Uint8ClampedArray",
          "Int16Array",
          "Uint16Array",
          "Int32Array",
          "Uint32Array",
          "Float32Array",
          "Float64Array",
          "BigInt64Array",
          "BigUint64Array"
        );
      },
      isStringObject,
      isNumberObject,
      isBooleanObject,
      isBigIntObject,
      isSymbolObject
    };
  }
});

// src/internal/bootstrap/realm.js
var require_realm = __commonJS({
  "src/internal/bootstrap/realm.js"(exports, module) {
    "use strict";
    var builtinModules = [
      "_http_agent",
      "_http_client",
      "_http_common",
      "_http_incoming",
      "_http_outgoing",
      "_http_server",
      "_stream_duplex",
      "_stream_passthrough",
      "_stream_readable",
      "_stream_transform",
      "_stream_wrap",
      "_stream_writable",
      "_tls_common",
      "_tls_wrap",
      "assert",
      "assert/strict",
      "async_hooks",
      "buffer",
      "child_process",
      "cluster",
      "console",
      "constants",
      "crypto",
      "dgram",
      "diagnostics_channel",
      "dns",
      "dns/promises",
      "domain",
      "events",
      "fs",
      "fs/promises",
      "http",
      "http2",
      "https",
      "inspector",
      "module",
      "Module",
      "net",
      "os",
      "path",
      "path/posix",
      "path/win32",
      "perf_hooks",
      "process",
      "punycode",
      "querystring",
      "readline",
      "readline/promises",
      "repl",
      "stream",
      "stream/consumers",
      "stream/promises",
      "stream/web",
      "string_decoder",
      "sys",
      "timers",
      "timers/promises",
      "tls",
      "trace_events",
      "tty",
      "url",
      "util",
      "util/types",
      "v8",
      "vm",
      "wasi",
      "worker_threads",
      "zlib"
    ];
    module.exports.BuiltinModule = {
      exists(s) {
        if (s === "internal/modules/cjs/foo") {
          return false;
        }
        return s.startsWith("internal/") || builtinModules.indexOf(s) !== -1;
      }
    };
  }
});

// src/internal/validators.js
var require_validators = __commonJS({
  "src/internal/validators.js"(exports, module) {
    "use strict";
    var {
      ArrayIsArray
    } = require_primordials();
    var {
      hideStackFrames,
      codes: {
        ERR_INVALID_ARG_TYPE
      }
    } = require_errors();
    var kValidateObjectNone = 0;
    var kValidateObjectAllowNullable = 1 << 0;
    var kValidateObjectAllowArray = 1 << 1;
    var kValidateObjectAllowFunction = 1 << 2;
    var validateObject = hideStackFrames(
      (value, name, options = kValidateObjectNone) => {
        if (options === kValidateObjectNone) {
          if (value === null || ArrayIsArray(value)) {
            throw new ERR_INVALID_ARG_TYPE(name, "Object", value);
          }
          if (typeof value !== "object") {
            throw new ERR_INVALID_ARG_TYPE(name, "Object", value);
          }
        } else {
          const throwOnNullable = (kValidateObjectAllowNullable & options) === 0;
          if (throwOnNullable && value === null) {
            throw new ERR_INVALID_ARG_TYPE(name, "Object", value);
          }
          const throwOnArray = (kValidateObjectAllowArray & options) === 0;
          if (throwOnArray && ArrayIsArray(value)) {
            throw new ERR_INVALID_ARG_TYPE(name, "Object", value);
          }
          const throwOnFunction = (kValidateObjectAllowFunction & options) === 0;
          const typeofValue = typeof value;
          if (typeofValue !== "object" && (throwOnFunction || typeofValue !== "function")) {
            throw new ERR_INVALID_ARG_TYPE(name, "Object", value);
          }
        }
      }
    );
    function validateString(value, name) {
      if (typeof value !== "string")
        throw new ERR_INVALID_ARG_TYPE(name, "string", value);
    }
    module.exports = {
      kValidateObjectNone,
      kValidateObjectAllowNullable,
      kValidateObjectAllowArray,
      kValidateObjectAllowFunction,
      validateObject,
      validateString
    };
  }
});

// src/url.js
var require_url = __commonJS({
  "src/url.js"(exports, module) {
    "use strict";
    module.exports = URL;
  }
});

// src/internal/constants.js
var require_constants = __commonJS({
  "src/internal/constants.js"(exports, module) {
    "use strict";
    module.exports = {
      // Non-alphabetic chars.
      CHAR_DOT: 46,
      /* . */
      CHAR_FORWARD_SLASH: 47,
      /* / */
      CHAR_BACKWARD_SLASH: 92
      /* \ */
    };
  }
});

// src/path.js
var require_path = __commonJS({
  "src/path.js"(exports, module) {
    "use strict";
    var {
      StringPrototypeCharCodeAt,
      StringPrototypeLastIndexOf,
      StringPrototypeSlice
    } = require_primordials();
    var {
      CHAR_DOT,
      CHAR_FORWARD_SLASH
    } = require_constants();
    var {
      validateString
    } = require_validators();
    function posixCwd() {
      return "/";
    }
    function isPosixPathSeparator(code) {
      return code === CHAR_FORWARD_SLASH;
    }
    function normalizeString(path, allowAboveRoot, separator, isPathSeparator) {
      let res = "";
      let lastSegmentLength = 0;
      let lastSlash = -1;
      let dots = 0;
      let code = 0;
      for (let i = 0; i <= path.length; ++i) {
        if (i < path.length)
          code = StringPrototypeCharCodeAt(path, i);
        else if (isPathSeparator(code))
          break;
        else
          code = CHAR_FORWARD_SLASH;
        if (isPathSeparator(code)) {
          if (lastSlash === i - 1 || dots === 1) {
          } else if (dots === 2) {
            if (res.length < 2 || lastSegmentLength !== 2 || StringPrototypeCharCodeAt(res, res.length - 1) !== CHAR_DOT || StringPrototypeCharCodeAt(res, res.length - 2) !== CHAR_DOT) {
              if (res.length > 2) {
                const lastSlashIndex = StringPrototypeLastIndexOf(res, separator);
                if (lastSlashIndex === -1) {
                  res = "";
                  lastSegmentLength = 0;
                } else {
                  res = StringPrototypeSlice(res, 0, lastSlashIndex);
                  lastSegmentLength = res.length - 1 - StringPrototypeLastIndexOf(res, separator);
                }
                lastSlash = i;
                dots = 0;
                continue;
              } else if (res.length !== 0) {
                res = "";
                lastSegmentLength = 0;
                lastSlash = i;
                dots = 0;
                continue;
              }
            }
            if (allowAboveRoot) {
              res += res.length > 0 ? `${separator}..` : "..";
              lastSegmentLength = 2;
            }
          } else {
            if (res.length > 0)
              res += `${separator}${StringPrototypeSlice(path, lastSlash + 1, i)}`;
            else
              res = StringPrototypeSlice(path, lastSlash + 1, i);
            lastSegmentLength = i - lastSlash - 1;
          }
          lastSlash = i;
          dots = 0;
        } else if (code === CHAR_DOT && dots !== -1) {
          ++dots;
        } else {
          dots = -1;
        }
      }
      return res;
    }
    function resolve(...args) {
      if (args.length === 0 || args.length === 1 && (args[0] === "" || args[0] === ".")) {
        const cwd = posixCwd();
        if (StringPrototypeCharCodeAt(cwd, 0) === CHAR_FORWARD_SLASH) {
          return cwd;
        }
      }
      let resolvedPath = "";
      let resolvedAbsolute = false;
      for (let i = args.length - 1; i >= 0 && !resolvedAbsolute; i--) {
        const path = args[i];
        validateString(path, `paths[${i}]`);
        if (path.length === 0) {
          continue;
        }
        resolvedPath = `${path}/${resolvedPath}`;
        resolvedAbsolute = StringPrototypeCharCodeAt(path, 0) === CHAR_FORWARD_SLASH;
      }
      if (!resolvedAbsolute) {
        const cwd = posixCwd();
        resolvedPath = `${cwd}/${resolvedPath}`;
        resolvedAbsolute = StringPrototypeCharCodeAt(cwd, 0) === CHAR_FORWARD_SLASH;
      }
      resolvedPath = normalizeString(resolvedPath, !resolvedAbsolute, "/", isPosixPathSeparator);
      if (resolvedAbsolute) {
        return `/${resolvedPath}`;
      }
      return resolvedPath.length > 0 ? resolvedPath : ".";
    }
    module.exports = {
      isPosixPathSeparator,
      normalizeString,
      resolve
    };
  }
});

// src/internal/url.js
var require_url2 = __commonJS({
  "src/internal/url.js"(exports, module) {
    "use strict";
    var {
      StringPrototypeCharCodeAt,
      StringPrototypeIncludes,
      StringPrototypeReplace
    } = require_primordials();
    var URL2 = require_url();
    var {
      CHAR_FORWARD_SLASH
    } = require_constants();
    var path = require_path();
    var percentRegEx = /%/g;
    var backslashRegEx = /\\/g;
    var newlineRegEx = /\n/g;
    var carriageReturnRegEx = /\r/g;
    var tabRegEx = /\t/g;
    function encodePathChars(filepath) {
      if (StringPrototypeIncludes(filepath, "%"))
        filepath = StringPrototypeReplace(filepath, percentRegEx, "%25");
      if (StringPrototypeIncludes(filepath, "\\"))
        filepath = StringPrototypeReplace(filepath, backslashRegEx, "%5C");
      if (StringPrototypeIncludes(filepath, "\n"))
        filepath = StringPrototypeReplace(filepath, newlineRegEx, "%0A");
      if (StringPrototypeIncludes(filepath, "\r"))
        filepath = StringPrototypeReplace(filepath, carriageReturnRegEx, "%0D");
      if (StringPrototypeIncludes(filepath, "	"))
        filepath = StringPrototypeReplace(filepath, tabRegEx, "%09");
      return filepath;
    }
    function pathToFileURL(filepath) {
      const outURL = new URL2("file://");
      let resolved = path.resolve(filepath);
      const filePathLast = StringPrototypeCharCodeAt(
        filepath,
        filepath.length - 1
      );
      if (filePathLast === CHAR_FORWARD_SLASH && resolved[resolved.length - 1] !== path.sep)
        resolved += "/";
      outURL.pathname = encodePathChars(resolved);
      return outURL;
    }
    module.exports = {
      pathToFileURL,
      URL: URL2
    };
  }
});

// src/buffer.js
var require_buffer = __commonJS({
  "src/buffer.js"(exports) {
    "use strict";
    var primordials = require_primordials();
    var {
      ArrayPrototypeMap
    } = primordials;
    var Buffer2 = class {
      hexSlice(start = 0, end) {
        return ArrayPrototypeMap(
          this.slice(start, end),
          (x) => ("00" + x.toString(16)).slice(-2)
        ).join("");
      }
    };
    exports.Buffer = Buffer2;
  }
});

// src/inspect.js
var require_inspect = __commonJS({
  "src/inspect.js"(exports, module) {
    "use strict";
    var primordials = require_primordials();
    var {
      AggregateError,
      AggregateErrorPrototype,
      Array: Array2,
      ArrayBuffer,
      ArrayBufferPrototype,
      ArrayIsArray,
      ArrayPrototype,
      ArrayPrototypeFilter,
      ArrayPrototypeForEach,
      ArrayPrototypeIncludes,
      ArrayPrototypeIndexOf,
      ArrayPrototypeJoin,
      ArrayPrototypeMap,
      ArrayPrototypePop,
      ArrayPrototypePush,
      ArrayPrototypePushApply,
      ArrayPrototypeSlice,
      ArrayPrototypeSort,
      ArrayPrototypeSplice,
      ArrayPrototypeUnshift,
      BigIntPrototypeValueOf,
      Boolean,
      BooleanPrototype,
      BooleanPrototypeValueOf,
      DataView,
      DataViewPrototype,
      Date,
      DatePrototype,
      DatePrototypeGetTime,
      DatePrototypeToISOString,
      DatePrototypeToString,
      Error: Error2,
      ErrorPrototype,
      ErrorPrototypeToString,
      Function: Function2,
      FunctionPrototype,
      FunctionPrototypeBind,
      FunctionPrototypeCall,
      FunctionPrototypeSymbolHasInstance,
      FunctionPrototypeToString,
      JSONStringify,
      Map,
      MapPrototype,
      MapPrototypeEntries,
      MapPrototypeGetSize,
      MathFloor,
      MathMax,
      MathMin,
      MathRound,
      MathSqrt,
      MathTrunc,
      Number,
      NumberIsFinite,
      NumberIsNaN,
      NumberParseFloat,
      NumberParseInt,
      NumberPrototype,
      NumberPrototypeToString,
      NumberPrototypeValueOf,
      Object: Object2,
      ObjectAssign,
      ObjectDefineProperty,
      ObjectGetOwnPropertyDescriptor,
      ObjectGetOwnPropertyNames,
      ObjectGetOwnPropertySymbols,
      ObjectGetPrototypeOf,
      ObjectIs,
      ObjectKeys,
      ObjectPrototype,
      ObjectPrototypeHasOwnProperty,
      ObjectPrototypePropertyIsEnumerable,
      ObjectPrototypeToString,
      ObjectSeal,
      ObjectSetPrototypeOf,
      Promise: Promise2,
      PromisePrototype,
      RangeError,
      RangeErrorPrototype,
      ReflectApply,
      ReflectOwnKeys,
      RegExp,
      RegExpPrototype,
      RegExpPrototypeExec,
      RegExpPrototypeSymbolReplace,
      RegExpPrototypeSymbolSplit,
      RegExpPrototypeToString,
      SafeMap,
      SafeSet,
      SafeStringIterator,
      Set,
      SetPrototype,
      SetPrototypeGetSize,
      SetPrototypeValues,
      String: String2,
      StringPrototype,
      StringPrototypeCharCodeAt,
      StringPrototypeCodePointAt,
      StringPrototypeEndsWith,
      StringPrototypeIncludes,
      StringPrototypeIndexOf,
      StringPrototypeLastIndexOf,
      StringPrototypeNormalize,
      StringPrototypePadEnd,
      StringPrototypePadStart,
      StringPrototypeRepeat,
      StringPrototypeReplace,
      StringPrototypeReplaceAll,
      StringPrototypeSlice,
      StringPrototypeSplit,
      StringPrototypeStartsWith,
      StringPrototypeToLowerCase,
      StringPrototypeValueOf,
      SymbolIterator,
      SymbolPrototypeToString,
      SymbolPrototypeValueOf,
      SymbolToPrimitive,
      SymbolToStringTag,
      TypeError: TypeError2,
      TypeErrorPrototype,
      TypedArray,
      TypedArrayPrototype,
      TypedArrayPrototypeGetLength,
      TypedArrayPrototypeGetSymbolToStringTag,
      Uint8Array: Uint8Array2,
      WeakMap,
      WeakMapPrototype,
      WeakSet: WeakSet2,
      WeakSetPrototype,
      globalThis: globalThis2,
      internalBinding,
      uncurryThis
    } = primordials;
    var {
      constants: {
        ALL_PROPERTIES,
        ONLY_ENUMERABLE,
        kPending,
        kRejected
      },
      getOwnNonIndexProperties,
      getPromiseDetails,
      getProxyDetails,
      previewEntries,
      getConstructorName: internalGetConstructorName,
      getExternalValue,
      // eslint-disable-next-line node-core/prefer-primordials
      Proxy: Proxy2
    } = require_util();
    var {
      customInspectSymbol,
      isError,
      join,
      removeColors
    } = require_util2();
    var {
      isStackOverflowError
    } = require_errors();
    var {
      isAsyncFunction,
      isGeneratorFunction,
      isAnyArrayBuffer,
      isArrayBuffer,
      isArgumentsObject,
      isBoxedPrimitive,
      isDataView,
      isExternal,
      isMap,
      isMapIterator,
      isModuleNamespaceObject,
      isNativeError,
      isPromise,
      isSet,
      isSetIterator,
      isWeakMap,
      isWeakSet,
      isRegExp,
      isDate,
      isTypedArray,
      isStringObject,
      isNumberObject,
      isBooleanObject,
      isBigIntObject
    } = require_types();
    var assert = require_assert();
    var { BuiltinModule } = require_realm();
    var {
      validateObject,
      validateString,
      kValidateObjectAllowArray
    } = require_validators();
    var hexSlice;
    var internalUrl;
    var internalUrlContextSymbols;
    function pathToFileUrlHref(filepath) {
      internalUrl = internalUrl || require_url2();
      return internalUrl.pathToFileURL(filepath).href;
    }
    function isURL(value) {
      internalUrl = internalUrl || require_url2();
      return typeof value.href === "string" && value instanceof internalUrl.URL;
    }
    function removeInternalUrlContextSymbol(keys) {
      internalUrlContextSymbols = internalUrlContextSymbols || ObjectGetOwnPropertySymbols(new internalUrl.URL("http://user:pass@localhost:8080/?foo=bar#baz"));
      return keys.filter((v) => internalUrlContextSymbols[v] === -1);
    }
    var builtInObjects = new SafeSet(
      ArrayPrototypeFilter(
        ObjectGetOwnPropertyNames(globalThis2),
        (e) => RegExpPrototypeExec(/^[A-Z][a-zA-Z0-9]+$/, e) !== null
      )
    );
    var isUndetectableObject = (v) => typeof v === "undefined" && v !== void 0;
    var inspectDefaultOptions = ObjectSeal({
      showHidden: false,
      depth: 2,
      colors: false,
      customInspect: true,
      showProxy: false,
      maxArrayLength: 100,
      maxStringLength: 1e4,
      breakLength: 80,
      compact: 3,
      sorted: false,
      getters: false,
      numericSeparator: false
    });
    var kObjectType = 0;
    var kArrayType = 1;
    var kArrayExtrasType = 2;
    var strEscapeSequencesRegExp = /[\x00-\x1f\x27\x5c\x7f-\x9f]|[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/;
    var strEscapeSequencesReplacer = /[\x00-\x1f\x27\x5c\x7f-\x9f]|[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g;
    var strEscapeSequencesRegExpSingle = /[\x00-\x1f\x5c\x7f-\x9f]|[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/;
    var strEscapeSequencesReplacerSingle = /[\x00-\x1f\x5c\x7f-\x9f]|[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g;
    var keyStrRegExp = /^[a-zA-Z_][a-zA-Z_0-9]*$/;
    var numberRegExp = /^(0|[1-9][0-9]*)$/;
    var coreModuleRegExp = /^ {4}at (?:[^/\\(]+ \(|)node:(.+):\d+:\d+\)?$/;
    var classRegExp = /^(\s+[^(]*?)\s*{/;
    var stripCommentsRegExp = /(\/\/.*?\n)|(\/\*(.|\n)*?\*\/)/g;
    var kMinLineLength = 16;
    var kWeak = 0;
    var kIterator = 1;
    var kMapEntries = 2;
    var meta = [
      "\\x00",
      "\\x01",
      "\\x02",
      "\\x03",
      "\\x04",
      "\\x05",
      "\\x06",
      "\\x07",
      // x07
      "\\b",
      "\\t",
      "\\n",
      "\\x0B",
      "\\f",
      "\\r",
      "\\x0E",
      "\\x0F",
      // x0F
      "\\x10",
      "\\x11",
      "\\x12",
      "\\x13",
      "\\x14",
      "\\x15",
      "\\x16",
      "\\x17",
      // x17
      "\\x18",
      "\\x19",
      "\\x1A",
      "\\x1B",
      "\\x1C",
      "\\x1D",
      "\\x1E",
      "\\x1F",
      // x1F
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "\\'",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      // x2F
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      // x3F
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      // x4F
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "\\\\",
      "",
      "",
      "",
      // x5F
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      // x6F
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "\\x7F",
      // x7F
      "\\x80",
      "\\x81",
      "\\x82",
      "\\x83",
      "\\x84",
      "\\x85",
      "\\x86",
      "\\x87",
      // x87
      "\\x88",
      "\\x89",
      "\\x8A",
      "\\x8B",
      "\\x8C",
      "\\x8D",
      "\\x8E",
      "\\x8F",
      // x8F
      "\\x90",
      "\\x91",
      "\\x92",
      "\\x93",
      "\\x94",
      "\\x95",
      "\\x96",
      "\\x97",
      // x97
      "\\x98",
      "\\x99",
      "\\x9A",
      "\\x9B",
      "\\x9C",
      "\\x9D",
      "\\x9E",
      "\\x9F"
      // x9F
    ];
    var ansi = new RegExp(
      "(?:\\u001B\\][\\s\\S]*?(?:\\u0007|\\u001B\\u005C|\\u009C))|[\\u001B\\u009B][[\\]()#;?]*(?:\\d{1,4}(?:[;:]\\d{0,4})*)?[\\dA-PR-TZcf-nq-uy=><~]",
      "g"
    );
    var getStringWidth;
    function getUserOptions(ctx, isCrossContext) {
      const ret = {
        stylize: ctx.stylize,
        showHidden: ctx.showHidden,
        depth: ctx.depth,
        colors: ctx.colors,
        customInspect: ctx.customInspect,
        showProxy: ctx.showProxy,
        maxArrayLength: ctx.maxArrayLength,
        maxStringLength: ctx.maxStringLength,
        breakLength: ctx.breakLength,
        compact: ctx.compact,
        sorted: ctx.sorted,
        getters: ctx.getters,
        numericSeparator: ctx.numericSeparator,
        ...ctx.userOptions
      };
      if (isCrossContext) {
        ObjectSetPrototypeOf(ret, null);
        for (const key of ObjectKeys(ret)) {
          if ((typeof ret[key] === "object" || typeof ret[key] === "function") && ret[key] !== null) {
            delete ret[key];
          }
        }
        ret.stylize = ObjectSetPrototypeOf((value, flavour) => {
          let stylized;
          try {
            stylized = `${ctx.stylize(value, flavour)}`;
          } catch {
          }
          if (typeof stylized !== "string") return value;
          return stylized;
        }, null);
      }
      return ret;
    }
    function inspect2(value, opts) {
      const ctx = {
        budget: {},
        indentationLvl: 0,
        seen: [],
        currentDepth: 0,
        stylize: stylizeNoColor,
        showHidden: inspectDefaultOptions.showHidden,
        depth: inspectDefaultOptions.depth,
        colors: inspectDefaultOptions.colors,
        customInspect: inspectDefaultOptions.customInspect,
        showProxy: inspectDefaultOptions.showProxy,
        maxArrayLength: inspectDefaultOptions.maxArrayLength,
        maxStringLength: inspectDefaultOptions.maxStringLength,
        breakLength: inspectDefaultOptions.breakLength,
        compact: inspectDefaultOptions.compact,
        sorted: inspectDefaultOptions.sorted,
        getters: inspectDefaultOptions.getters,
        numericSeparator: inspectDefaultOptions.numericSeparator
      };
      if (arguments.length > 1) {
        if (arguments.length > 2) {
          if (arguments[2] !== void 0) {
            ctx.depth = arguments[2];
          }
          if (arguments.length > 3 && arguments[3] !== void 0) {
            ctx.colors = arguments[3];
          }
        }
        if (typeof opts === "boolean") {
          ctx.showHidden = opts;
        } else if (opts) {
          const optKeys = ObjectKeys(opts);
          for (let i = 0; i < optKeys.length; ++i) {
            const key = optKeys[i];
            if (ObjectPrototypeHasOwnProperty(inspectDefaultOptions, key) || key === "stylize") {
              ctx[key] = opts[key];
            } else if (ctx.userOptions === void 0) {
              ctx.userOptions = opts;
            }
          }
        }
      }
      if (ctx.colors) ctx.stylize = stylizeWithColor;
      if (ctx.maxArrayLength === null) ctx.maxArrayLength = Infinity;
      if (ctx.maxStringLength === null) ctx.maxStringLength = Infinity;
      return formatValue(ctx, value, 0);
    }
    inspect2.custom = customInspectSymbol;
    ObjectDefineProperty(inspect2, "defaultOptions", {
      __proto__: null,
      get() {
        return inspectDefaultOptions;
      },
      set(options) {
        validateObject(options, "options");
        return ObjectAssign(inspectDefaultOptions, options);
      }
    });
    var defaultFG = 39;
    var defaultBG = 49;
    inspect2.colors = {
      __proto__: null,
      reset: [0, 0],
      bold: [1, 22],
      dim: [2, 22],
      // Alias: faint
      italic: [3, 23],
      underline: [4, 24],
      blink: [5, 25],
      // Swap foreground and background colors
      inverse: [7, 27],
      // Alias: swapcolors, swapColors
      hidden: [8, 28],
      // Alias: conceal
      strikethrough: [9, 29],
      // Alias: strikeThrough, crossedout, crossedOut
      doubleunderline: [21, 24],
      // Alias: doubleUnderline
      black: [30, defaultFG],
      red: [31, defaultFG],
      green: [32, defaultFG],
      yellow: [33, defaultFG],
      blue: [34, defaultFG],
      magenta: [35, defaultFG],
      cyan: [36, defaultFG],
      white: [37, defaultFG],
      bgBlack: [40, defaultBG],
      bgRed: [41, defaultBG],
      bgGreen: [42, defaultBG],
      bgYellow: [43, defaultBG],
      bgBlue: [44, defaultBG],
      bgMagenta: [45, defaultBG],
      bgCyan: [46, defaultBG],
      bgWhite: [47, defaultBG],
      framed: [51, 54],
      overlined: [53, 55],
      gray: [90, defaultFG],
      // Alias: grey, blackBright
      redBright: [91, defaultFG],
      greenBright: [92, defaultFG],
      yellowBright: [93, defaultFG],
      blueBright: [94, defaultFG],
      magentaBright: [95, defaultFG],
      cyanBright: [96, defaultFG],
      whiteBright: [97, defaultFG],
      bgGray: [100, defaultBG],
      // Alias: bgGrey, bgBlackBright
      bgRedBright: [101, defaultBG],
      bgGreenBright: [102, defaultBG],
      bgYellowBright: [103, defaultBG],
      bgBlueBright: [104, defaultBG],
      bgMagentaBright: [105, defaultBG],
      bgCyanBright: [106, defaultBG],
      bgWhiteBright: [107, defaultBG]
    };
    function defineColorAlias(target, alias) {
      ObjectDefineProperty(inspect2.colors, alias, {
        __proto__: null,
        get() {
          return this[target];
        },
        set(value) {
          this[target] = value;
        },
        configurable: true,
        enumerable: false
      });
    }
    defineColorAlias("gray", "grey");
    defineColorAlias("gray", "blackBright");
    defineColorAlias("bgGray", "bgGrey");
    defineColorAlias("bgGray", "bgBlackBright");
    defineColorAlias("dim", "faint");
    defineColorAlias("strikethrough", "crossedout");
    defineColorAlias("strikethrough", "strikeThrough");
    defineColorAlias("strikethrough", "crossedOut");
    defineColorAlias("hidden", "conceal");
    defineColorAlias("inverse", "swapColors");
    defineColorAlias("inverse", "swapcolors");
    defineColorAlias("doubleunderline", "doubleUnderline");
    inspect2.styles = ObjectAssign({ __proto__: null }, {
      special: "cyan",
      number: "yellow",
      bigint: "yellow",
      boolean: "yellow",
      undefined: "grey",
      null: "bold",
      string: "green",
      symbol: "green",
      date: "magenta",
      // "name": intentionally not styling
      regexp: highlightRegExp,
      module: "underline"
    });
    inspect2.styles.regexp.colors = ["green", "red", "yellow", "cyan", "magenta"];
    var highlightRegExpColors = inspect2.styles.regexp.colors.slice();
    function highlightRegExp(regexpString) {
      let out = "";
      let i = 0;
      let depth = 0;
      let inClass = false;
      const paletteNames = highlightRegExp.colors?.length > 0 ? highlightRegExp.colors : highlightRegExpColors;
      const palette = paletteNames.reduce((acc, name) => {
        const color = inspect2.colors[name];
        if (color) acc.push([`\x1B[${color[0]}m`, `\x1B[${color[1]}m`]);
        return acc;
      }, []);
      function writeGroup(start, end, decreaseDepth = 1) {
        let seq = "";
        i++;
        while (i < regexpString.length && regexpString[i] !== end) {
          seq += regexpString[i++];
        }
        if (i < regexpString.length) {
          depth -= decreaseDepth;
          write(start);
          writeDepth(seq, 1, 1);
          write(end);
          depth += decreaseDepth;
        } else {
          writeDepth(start, 1, -seq.length);
        }
      }
      const write = (str) => {
        const idx = depth % palette.length;
        const color = palette[idx] ?? palette[0];
        out += color[0] + str + color[1];
        return idx;
      };
      function writeDepth(str, incDepth, incI) {
        depth += incDepth;
        write(str);
        depth -= incDepth;
        i += incI;
      }
      write("/");
      depth++;
      i = 1;
      while (i < regexpString.length) {
        const ch = regexpString[i];
        if (inClass) {
          if (ch === "\\") {
            let seq = "\\";
            i++;
            if (i < regexpString.length) {
              seq += regexpString[i++];
              const next = seq[1];
              if (next === "u" && regexpString[i] === "{") {
                writeGroup(`${seq}{`, "}", 0);
                continue;
              } else if ((next === "p" || next === "P") && regexpString[i] === "{") {
                writeGroup(`${seq}{`, "}", 0);
                continue;
              } else if (seq[1] === "x") {
                seq += regexpString.slice(i, i + 2);
                i += 2;
              }
            }
            write(seq);
          } else if (ch === "]") {
            depth--;
            write("]");
            i++;
            inClass = false;
          } else if (ch === "-" && regexpString[i - 1] !== "[" && i + 1 < regexpString.length && regexpString[i + 1] !== "]") {
            writeDepth("-", 1, 1);
          } else {
            write(ch);
            i++;
          }
        } else if (ch === "[") {
          write("[");
          depth++;
          i++;
          inClass = true;
        } else if (ch === "(") {
          write("(");
          depth++;
          i++;
          if (i < regexpString.length && regexpString[i] === "?") {
            i++;
            const a = i < regexpString.length ? regexpString[i] : "";
            if (a === ":" || a === "=" || a === "!") {
              writeDepth(`?${a}`, -1, 1);
            } else {
              const b = i + 1 < regexpString.length ? regexpString[i + 1] : "";
              if (a === "<" && (b === "=" || b === "!")) {
                writeDepth(`?<${b}`, -1, 2);
              } else if (a === "<") {
                i++;
                const start = i;
                while (i < regexpString.length && regexpString[i] !== ">") {
                  i++;
                }
                const name = regexpString.slice(start, i);
                if (i < regexpString.length && regexpString[i] === ">") {
                  depth--;
                  write("?<");
                  writeDepth(name, 1, 0);
                  write(">");
                  depth++;
                  i++;
                } else {
                  writeDepth("?<", -1, 0);
                  write(name);
                }
              } else {
                write("?");
              }
            }
          }
        } else if (ch === ")") {
          depth--;
          write(")");
          i++;
        } else if (ch === "\\") {
          let seq = "\\";
          i++;
          if (i < regexpString.length) {
            seq += regexpString[i++];
            const next = seq[1];
            if (i < regexpString.length) {
              if (next === "u" && regexpString[i] === "{") {
                writeGroup(`${seq}{`, "}", 0);
                continue;
              } else if (next === "x") {
                seq += regexpString.slice(i, i + 2);
                i += 2;
              } else if (next >= "0" && next <= "9") {
                while (i < regexpString.length && regexpString[i] >= "0" && regexpString[i] <= "9") {
                  seq += regexpString[i++];
                }
              } else if (next === "k" && regexpString[i] === "<") {
                writeGroup(`${seq}<`, ">");
                continue;
              } else if ((next === "p" || next === "P") && regexpString[i] === "{") {
                writeGroup(`${seq}{`, "}", 0);
                continue;
              }
            }
          }
          writeDepth(seq, 1, 0);
        } else if (ch === "|" || ch === "+" || ch === "*" || ch === "?" || ch === "," || ch === "^" || ch === "$") {
          writeDepth(ch, 3, 1);
        } else if (ch === "{") {
          i++;
          let digits = "";
          while (i < regexpString.length && regexpString[i] >= "0" && regexpString[i] <= "9") {
            digits += regexpString[i++];
          }
          if (digits) {
            write("{");
            depth++;
            writeDepth(digits, 1, 0);
          }
          if (i < regexpString.length) {
            if (regexpString[i] === ",") {
              if (!digits) {
                write("{");
                depth++;
              }
              write(",");
              i++;
            } else if (!digits) {
              depth += 1;
              write("{");
              depth -= 1;
              continue;
            }
          }
          let digits2 = "";
          while (i < regexpString.length && regexpString[i] >= "0" && regexpString[i] <= "9") {
            digits2 += regexpString[i++];
          }
          if (digits2) {
            writeDepth(digits2, 1, 0);
          }
          if (i < regexpString.length && regexpString[i] === "}") {
            depth--;
            write("}");
            i++;
          }
          if (i < regexpString.length && regexpString[i] === "?") {
            writeDepth("?", 3, 1);
          }
        } else if (ch === ".") {
          writeDepth(ch, 2, 1);
        } else if (ch === "/") {
          break;
        } else {
          writeDepth(ch, 1, 1);
        }
      }
      writeDepth("/", -1, 1);
      if (i < regexpString.length) {
        write(regexpString.slice(i));
      }
      return out;
    }
    function addQuotes(str, quotes) {
      if (quotes === -1) {
        return `"${str}"`;
      }
      if (quotes === -2) {
        return `\`${str}\``;
      }
      return `'${str}'`;
    }
    function escapeFn(str) {
      const charCode = StringPrototypeCharCodeAt(str);
      return meta.length > charCode ? meta[charCode] : `\\u${NumberPrototypeToString(charCode, 16)}`;
    }
    function strEscape(str) {
      let escapeTest = strEscapeSequencesRegExp;
      let escapeReplace = strEscapeSequencesReplacer;
      let singleQuote = 39;
      if (StringPrototypeIncludes(str, "'")) {
        if (!StringPrototypeIncludes(str, '"')) {
          singleQuote = -1;
        } else if (!StringPrototypeIncludes(str, "`") && !StringPrototypeIncludes(str, "${")) {
          singleQuote = -2;
        }
        if (singleQuote !== 39) {
          escapeTest = strEscapeSequencesRegExpSingle;
          escapeReplace = strEscapeSequencesReplacerSingle;
        }
      }
      if (str.length < 5e3 && RegExpPrototypeExec(escapeTest, str) === null)
        return addQuotes(str, singleQuote);
      if (str.length > 100) {
        str = RegExpPrototypeSymbolReplace(escapeReplace, str, escapeFn);
        return addQuotes(str, singleQuote);
      }
      let result = "";
      let last = 0;
      for (let i = 0; i < str.length; i++) {
        const point = StringPrototypeCharCodeAt(str, i);
        if (point === singleQuote || point === 92 || point < 32 || point > 126 && point < 160) {
          if (last === i) {
            result += meta[point];
          } else {
            result += `${StringPrototypeSlice(str, last, i)}${meta[point]}`;
          }
          last = i + 1;
        } else if (point >= 55296 && point <= 57343) {
          if (point <= 56319 && i + 1 < str.length) {
            const point2 = StringPrototypeCharCodeAt(str, i + 1);
            if (point2 >= 56320 && point2 <= 57343) {
              i++;
              continue;
            }
          }
          result += `${StringPrototypeSlice(str, last, i)}\\u${NumberPrototypeToString(point, 16)}`;
          last = i + 1;
        }
      }
      if (last !== str.length) {
        result += StringPrototypeSlice(str, last);
      }
      return addQuotes(result, singleQuote);
    }
    function stylizeWithColor(str, styleType) {
      const style = inspect2.styles[styleType];
      if (style !== void 0) {
        const color = inspect2.colors[style];
        if (color !== void 0) {
          return `\x1B[${color[0]}m${str}\x1B[${color[1]}m`;
        }
        if (typeof style === "function") {
          return style(str);
        }
      }
      return str;
    }
    function stylizeNoColor(str) {
      return str;
    }
    function getEmptyFormatArray() {
      return [];
    }
    function isInstanceof(object, proto) {
      try {
        return object instanceof proto;
      } catch {
        return false;
      }
    }
    var wellKnownPrototypes = new SafeMap().set(ArrayPrototype, { name: "Array", constructor: Array2 }).set(ArrayBufferPrototype, { name: "ArrayBuffer", constructor: ArrayBuffer }).set(FunctionPrototype, { name: "Function", constructor: Function2 }).set(MapPrototype, { name: "Map", constructor: Map }).set(SetPrototype, { name: "Set", constructor: Set }).set(ObjectPrototype, { name: "Object", constructor: Object2 }).set(TypedArrayPrototype, { name: "TypedArray", constructor: TypedArray }).set(RegExpPrototype, { name: "RegExp", constructor: RegExp }).set(DatePrototype, { name: "Date", constructor: Date }).set(DataViewPrototype, { name: "DataView", constructor: DataView }).set(ErrorPrototype, { name: "Error", constructor: Error2 }).set(AggregateErrorPrototype, { name: "AggregateError", constructor: AggregateError }).set(RangeErrorPrototype, { name: "RangeError", constructor: RangeError }).set(TypeErrorPrototype, { name: "TypeError", constructor: TypeError2 }).set(BooleanPrototype, { name: "Boolean", constructor: Boolean }).set(NumberPrototype, { name: "Number", constructor: Number }).set(StringPrototype, { name: "String", constructor: String2 }).set(PromisePrototype, { name: "Promise", constructor: Promise2 }).set(WeakMapPrototype, { name: "WeakMap", constructor: WeakMap }).set(WeakSetPrototype, { name: "WeakSet", constructor: WeakSet2 });
    function getConstructorName(obj, ctx, recurseTimes, protoProps) {
      let firstProto;
      const tmp = obj;
      while (obj || isUndetectableObject(obj)) {
        const wellKnownPrototypeNameAndConstructor = wellKnownPrototypes.get(obj);
        if (wellKnownPrototypeNameAndConstructor !== void 0) {
          const { name, constructor } = wellKnownPrototypeNameAndConstructor;
          if (FunctionPrototypeSymbolHasInstance(constructor, tmp)) {
            if (protoProps !== void 0 && firstProto !== obj) {
              addPrototypeProperties(
                ctx,
                tmp,
                firstProto || tmp,
                recurseTimes,
                protoProps
              );
            }
            return name;
          }
        }
        const descriptor = ObjectGetOwnPropertyDescriptor(obj, "constructor");
        if (descriptor !== void 0 && typeof descriptor.value === "function" && descriptor.value.name !== "" && isInstanceof(tmp, descriptor.value)) {
          if (protoProps !== void 0 && (firstProto !== obj || !builtInObjects.has(descriptor.value.name))) {
            addPrototypeProperties(
              ctx,
              tmp,
              firstProto || tmp,
              recurseTimes,
              protoProps
            );
          }
          return String2(descriptor.value.name);
        }
        obj = ObjectGetPrototypeOf(obj);
        if (firstProto === void 0) {
          firstProto = obj;
        }
      }
      if (firstProto === null) {
        return null;
      }
      const res = internalGetConstructorName(tmp);
      if (recurseTimes > ctx.depth && ctx.depth !== null) {
        return `${res} <Complex prototype>`;
      }
      const protoConstr = getConstructorName(
        firstProto,
        ctx,
        recurseTimes + 1,
        protoProps
      );
      if (protoConstr === null) {
        return `${res} <${inspect2(firstProto, {
          ...ctx,
          customInspect: false,
          depth: -1
        })}>`;
      }
      return `${res} <${protoConstr}>`;
    }
    function addPrototypeProperties(ctx, main, obj, recurseTimes, output) {
      let depth = 0;
      let keys;
      let keySet;
      do {
        if (depth !== 0 || main === obj) {
          obj = ObjectGetPrototypeOf(obj);
          if (obj === null) {
            return;
          }
          const descriptor = ObjectGetOwnPropertyDescriptor(obj, "constructor");
          if (descriptor !== void 0 && typeof descriptor.value === "function" && builtInObjects.has(descriptor.value.name)) {
            return;
          }
        }
        if (depth === 0) {
          keySet = new SafeSet();
        } else {
          ArrayPrototypeForEach(keys, (key) => keySet.add(key));
        }
        keys = ReflectOwnKeys(obj);
        ArrayPrototypePush(ctx.seen, main);
        for (const key of keys) {
          if (key === "constructor" || ObjectPrototypeHasOwnProperty(main, key) || depth !== 0 && keySet.has(key)) {
            continue;
          }
          const desc = ObjectGetOwnPropertyDescriptor(obj, key);
          if (typeof desc.value === "function") {
            continue;
          }
          const value = formatProperty(
            ctx,
            obj,
            recurseTimes,
            key,
            kObjectType,
            desc,
            main
          );
          if (ctx.colors) {
            ArrayPrototypePush(output, `\x1B[2m${value}\x1B[22m`);
          } else {
            ArrayPrototypePush(output, value);
          }
        }
        ArrayPrototypePop(ctx.seen);
      } while (++depth !== 3);
    }
    function getPrefix(constructor, tag, fallback, size = "") {
      if (constructor === null) {
        if (tag !== "" && fallback !== tag) {
          return `[${fallback}${size}: null prototype] [${tag}] `;
        }
        return `[${fallback}${size}: null prototype] `;
      }
      if (tag !== "") {
        const dot = StringPrototypeLastIndexOf(tag, ".");
        if (constructor === (dot >= 1 ? StringPrototypeSlice(tag, dot + 1) : tag)) {
          return `${tag}${size} `;
        }
        return `${constructor}${size} [${tag}] `;
      }
      return `${constructor}${size} `;
    }
    function getKeys(value, showHidden) {
      let keys;
      const symbols = ObjectGetOwnPropertySymbols(value);
      if (showHidden) {
        keys = ObjectGetOwnPropertyNames(value);
        if (symbols.length !== 0)
          ArrayPrototypePushApply(keys, symbols);
      } else {
        try {
          keys = ObjectKeys(value);
        } catch (err) {
          assert(isNativeError(err) && err.name === "ReferenceError" && isModuleNamespaceObject(value));
          keys = ObjectGetOwnPropertyNames(value);
        }
        if (symbols.length !== 0) {
          const filter = (key) => ObjectPrototypePropertyIsEnumerable(value, key);
          ArrayPrototypePushApply(keys, ArrayPrototypeFilter(symbols, filter));
        }
      }
      return keys;
    }
    function getCtxStyle(value, constructor, tag) {
      let fallback = "";
      if (constructor === null) {
        fallback = internalGetConstructorName(value);
        if (fallback === tag) {
          fallback = "Object";
        }
      }
      return getPrefix(constructor, tag, fallback);
    }
    function formatProxy(ctx, proxy, recurseTimes) {
      if (recurseTimes > ctx.depth && ctx.depth !== null) {
        return ctx.stylize("Proxy [Array]", "special");
      }
      recurseTimes += 1;
      ctx.indentationLvl += 2;
      const res = [
        formatValue(ctx, proxy[0], recurseTimes),
        formatValue(ctx, proxy[1], recurseTimes)
      ];
      ctx.indentationLvl -= 2;
      return reduceToSingleString(
        ctx,
        res,
        "",
        ["Proxy [", "]"],
        kArrayExtrasType,
        recurseTimes
      );
    }
    function formatValue(ctx, value, recurseTimes, typedArray) {
      if (typeof value !== "object" && typeof value !== "function" && !isUndetectableObject(value)) {
        return formatPrimitive(ctx.stylize, value, ctx);
      }
      if (value === null) {
        return ctx.stylize("null", "null");
      }
      const context = value;
      let proxies = 0;
      let proxy = getProxyDetails(value, !!ctx.showProxy);
      if (proxy !== void 0) {
        if (ctx.showProxy) {
          if (proxy[0] === null) {
            return ctx.stylize("<Revoked Proxy>", "special");
          }
          return formatProxy(ctx, proxy, recurseTimes);
        }
        do {
          if (proxy === null) {
            let formatted2 = ctx.stylize("<Revoked Proxy>", "special");
            for (let i = 0; i < proxies; i++) {
              formatted2 = `${ctx.stylize("Proxy(", "special")}${formatted2}${ctx.stylize(")", "special")}`;
            }
            return formatted2;
          }
          value = proxy;
          proxy = getProxyDetails(value, false);
          proxies += 1;
        } while (proxy !== void 0);
      }
      if (ctx.customInspect) {
        const maybeCustom = value[customInspectSymbol];
        if (typeof maybeCustom === "function" && // Filter out the util module, its inspect function is special.
        maybeCustom !== inspect2 && // Also filter out any prototype objects using the circular check.
        ObjectGetOwnPropertyDescriptor(value, "constructor")?.value?.prototype !== value) {
          const depth = ctx.depth === null ? null : ctx.depth - recurseTimes;
          const isCrossContext = proxies !== 0 || !FunctionPrototypeSymbolHasInstance(Object2, context);
          const ret = FunctionPrototypeCall(
            maybeCustom,
            context,
            depth,
            getUserOptions(ctx, isCrossContext),
            inspect2
          );
          if (ret !== context) {
            if (typeof ret !== "string") {
              return formatValue(ctx, ret, recurseTimes);
            }
            return StringPrototypeReplaceAll(ret, "\n", `
${StringPrototypeRepeat(" ", ctx.indentationLvl)}`);
          }
        }
      }
      if (ctx.seen.includes(value)) {
        let index = 1;
        if (ctx.circular === void 0) {
          ctx.circular = new SafeMap();
          ctx.circular.set(value, index);
        } else {
          index = ctx.circular.get(value);
          if (index === void 0) {
            index = ctx.circular.size + 1;
            ctx.circular.set(value, index);
          }
        }
        return ctx.stylize(`[Circular *${index}]`, "special");
      }
      let formatted = formatRaw(ctx, value, recurseTimes, typedArray);
      if (proxies !== 0) {
        for (let i = 0; i < proxies; i++) {
          formatted = `${ctx.stylize("Proxy(", "special")}${formatted}${ctx.stylize(")", "special")}`;
        }
      }
      return formatted;
    }
    function formatRaw(ctx, value, recurseTimes, typedArray) {
      let keys;
      let protoProps;
      if (ctx.showHidden && (recurseTimes <= ctx.depth || ctx.depth === null)) {
        protoProps = [];
      }
      const constructor = getConstructorName(value, ctx, recurseTimes, protoProps);
      if (protoProps !== void 0 && protoProps.length === 0) {
        protoProps = void 0;
      }
      let tag = "";
      try {
        tag = value[SymbolToStringTag];
      } catch {
      }
      if (typeof tag !== "string" || tag !== "" && (ctx.showHidden ? ObjectPrototypeHasOwnProperty : ObjectPrototypePropertyIsEnumerable)(
        value,
        SymbolToStringTag
      )) {
        tag = "";
      }
      let base = "";
      let formatter = getEmptyFormatArray;
      let braces;
      let noIterator = true;
      let i;
      const filter = ctx.showHidden ? ALL_PROPERTIES : ONLY_ENUMERABLE;
      let extrasType = kObjectType;
      let extraKeys;
      if (SymbolIterator in value || constructor === null) {
        noIterator = false;
        if (ArrayIsArray(value)) {
          const prefix = constructor !== "Array" || tag !== "" ? getPrefix(constructor, tag, "Array", `(${value.length})`) : "";
          keys = getOwnNonIndexProperties(value, filter);
          braces = [`${prefix}[`, "]"];
          if (value.length === 0 && keys.length === 0 && protoProps === void 0)
            return `${braces[0]}]`;
          extrasType = kArrayExtrasType;
          formatter = formatArray;
        } else if (isSet(value)) {
          const size = SetPrototypeGetSize(value);
          const prefix = getPrefix(constructor, tag, "Set", `(${size})`);
          keys = getKeys(value, ctx.showHidden);
          formatter = constructor !== null ? FunctionPrototypeBind(formatSet, null, value) : FunctionPrototypeBind(formatSet, null, SetPrototypeValues(value));
          if (size === 0 && keys.length === 0 && protoProps === void 0)
            return `${prefix}{}`;
          braces = [`${prefix}{`, "}"];
        } else if (isMap(value)) {
          const size = MapPrototypeGetSize(value);
          const prefix = getPrefix(constructor, tag, "Map", `(${size})`);
          keys = getKeys(value, ctx.showHidden);
          formatter = constructor !== null ? FunctionPrototypeBind(formatMap, null, value) : FunctionPrototypeBind(formatMap, null, MapPrototypeEntries(value));
          if (size === 0 && keys.length === 0 && protoProps === void 0)
            return `${prefix}{}`;
          braces = [`${prefix}{`, "}"];
        } else if (isTypedArray(value)) {
          keys = getOwnNonIndexProperties(value, filter);
          let bound = value;
          let fallback = "";
          if (constructor === null) {
            fallback = TypedArrayPrototypeGetSymbolToStringTag(value);
            bound = new primordials[fallback](value);
          }
          const size = TypedArrayPrototypeGetLength(value);
          const prefix = getPrefix(constructor, tag, fallback, `(${size})`);
          braces = [`${prefix}[`, "]"];
          if (value.length === 0 && keys.length === 0 && !ctx.showHidden)
            return `${braces[0]}]`;
          formatter = FunctionPrototypeBind(formatTypedArray, null, bound, size);
          extrasType = kArrayExtrasType;
          if (ctx.showHidden) {
            extraKeys = ["BYTES_PER_ELEMENT", "length", "byteLength", "byteOffset", "buffer"];
            typedArray = true;
          }
        } else if (isMapIterator(value)) {
          keys = getKeys(value, ctx.showHidden);
          braces = getIteratorBraces("Map", tag);
          formatter = FunctionPrototypeBind(formatIterator, null, braces);
        } else if (isSetIterator(value)) {
          keys = getKeys(value, ctx.showHidden);
          braces = getIteratorBraces("Set", tag);
          formatter = FunctionPrototypeBind(formatIterator, null, braces);
        } else {
          noIterator = true;
        }
      }
      if (noIterator) {
        keys = getKeys(value, ctx.showHidden);
        braces = ["{", "}"];
        if (typeof value === "function") {
          base = getFunctionBase(ctx, value, constructor, tag);
          if (keys.length === 0 && protoProps === void 0)
            return ctx.stylize(base, "special");
        } else if (constructor === "Object") {
          if (isArgumentsObject(value)) {
            braces[0] = "[Arguments] {";
          } else if (tag !== "") {
            braces[0] = `${getPrefix(constructor, tag, "Object")}{`;
          }
          if (keys.length === 0 && protoProps === void 0) {
            return `${braces[0]}}`;
          }
        } else if (isRegExp(value)) {
          base = RegExpPrototypeToString(
            constructor !== null ? value : new RegExp(value)
          );
          const prefix = getPrefix(constructor, tag, "RegExp");
          if (prefix !== "RegExp ")
            base = `${prefix}${base}`;
          base = ctx.stylize(base, "regexp");
          if (keys.length === 0 && protoProps === void 0 || recurseTimes > ctx.depth && ctx.depth !== null) {
            return base;
          }
        } else if (isDate(value)) {
          base = NumberIsNaN(DatePrototypeGetTime(value)) ? DatePrototypeToString(value) : DatePrototypeToISOString(value);
          const prefix = getPrefix(constructor, tag, "Date");
          if (prefix !== "Date ")
            base = `${prefix}${base}`;
          if (keys.length === 0 && protoProps === void 0) {
            return ctx.stylize(base, "date");
          }
        } else if (isError(value)) {
          base = formatError(value, constructor, tag, ctx, keys);
          if (keys.length === 0 && protoProps === void 0)
            return base;
        } else if (isAnyArrayBuffer(value)) {
          const arrayType = isArrayBuffer(value) ? "ArrayBuffer" : "SharedArrayBuffer";
          const prefix = getPrefix(constructor, tag, arrayType);
          if (typedArray === void 0) {
            formatter = formatArrayBuffer;
          } else if (keys.length === 0 && protoProps === void 0) {
            return prefix + `{ [byteLength]: ${formatNumber(ctx.stylize, value.byteLength, false)} }`;
          }
          braces[0] = `${prefix}{`;
          extraKeys = ["byteLength"];
        } else if (isDataView(value)) {
          braces[0] = `${getPrefix(constructor, tag, "DataView")}{`;
          extraKeys = ["byteLength", "byteOffset", "buffer"];
        } else if (isPromise(value)) {
          braces[0] = `${getPrefix(constructor, tag, "Promise")}{`;
          formatter = formatPromise;
        } else if (isWeakSet(value)) {
          braces[0] = `${getPrefix(constructor, tag, "WeakSet")}{`;
          formatter = ctx.showHidden ? formatWeakSet : formatWeakCollection;
        } else if (isWeakMap(value)) {
          braces[0] = `${getPrefix(constructor, tag, "WeakMap")}{`;
          formatter = ctx.showHidden ? formatWeakMap : formatWeakCollection;
        } else if (isModuleNamespaceObject(value)) {
          braces[0] = `${getPrefix(constructor, tag, "Module")}{`;
          formatter = formatNamespaceObject.bind(null, keys);
        } else if (isBoxedPrimitive(value)) {
          base = getBoxedBase(value, ctx, keys, constructor, tag);
          if (keys.length === 0 && protoProps === void 0) {
            return base;
          }
        } else if (isURL(value) && !(recurseTimes > ctx.depth && ctx.depth !== null)) {
          keys = removeInternalUrlContextSymbol(keys);
          base = value.href;
          if (keys.length === 0 && protoProps === void 0) {
            return base;
          }
        } else {
          if (keys.length === 0 && protoProps === void 0) {
            if (isExternal(value)) {
              const address = getExternalValue(value).toString(16);
              return ctx.stylize(`[External: ${address}]`, "special");
            }
            return `${getCtxStyle(value, constructor, tag)}{}`;
          }
          braces[0] = `${getCtxStyle(value, constructor, tag)}{`;
        }
      }
      if (recurseTimes > ctx.depth && ctx.depth !== null) {
        let constructorName = StringPrototypeSlice(getCtxStyle(value, constructor, tag), 0, -1);
        if (constructor !== null)
          constructorName = `[${constructorName}]`;
        return ctx.stylize(constructorName, "special");
      }
      recurseTimes += 1;
      ctx.seen.push(value);
      ctx.currentDepth = recurseTimes;
      let output;
      const indentationLvl = ctx.indentationLvl;
      try {
        output = formatter(ctx, value, recurseTimes);
        if (extraKeys !== void 0) {
          for (i = 0; i < extraKeys.length; i++) {
            let formatted;
            try {
              formatted = formatExtraProperties(ctx, value, recurseTimes, extraKeys[i], typedArray);
            } catch {
              const tempValue = { [extraKeys[i]]: value.buffer[extraKeys[i]] };
              formatted = formatExtraProperties(ctx, tempValue, recurseTimes, extraKeys[i], typedArray);
            }
            ArrayPrototypePush(output, formatted);
          }
        }
        for (i = 0; i < keys.length; i++) {
          ArrayPrototypePush(
            output,
            formatProperty(ctx, value, recurseTimes, keys[i], extrasType)
          );
        }
        if (protoProps !== void 0) {
          ArrayPrototypePushApply(output, protoProps);
        }
      } catch (err) {
        if (!isStackOverflowError(err)) throw err;
        const constructorName = StringPrototypeSlice(getCtxStyle(value, constructor, tag), 0, -1);
        return handleMaxCallStackSize(ctx, err, constructorName, indentationLvl);
      }
      if (ctx.circular !== void 0) {
        const index = ctx.circular.get(value);
        if (index !== void 0) {
          const reference = ctx.stylize(`<ref *${index}>`, "special");
          if (ctx.compact !== true) {
            base = base === "" ? reference : `${reference} ${base}`;
          } else {
            braces[0] = `${reference} ${braces[0]}`;
          }
        }
      }
      ctx.seen.pop();
      if (ctx.sorted) {
        const comparator = ctx.sorted === true ? void 0 : ctx.sorted;
        if (extrasType === kObjectType) {
          ArrayPrototypeSort(output, comparator);
        } else if (keys.length > 1) {
          const sorted = ArrayPrototypeSort(ArrayPrototypeSlice(output, output.length - keys.length), comparator);
          ArrayPrototypeUnshift(sorted, output, output.length - keys.length, keys.length);
          ReflectApply(ArrayPrototypeSplice, null, sorted);
        }
      }
      const res = reduceToSingleString(
        ctx,
        output,
        base,
        braces,
        extrasType,
        recurseTimes,
        value
      );
      const budget = ctx.budget[ctx.indentationLvl] || 0;
      const newLength = budget + res.length;
      ctx.budget[ctx.indentationLvl] = newLength;
      if (newLength > 2 ** 27) {
        ctx.depth = -1;
      }
      return res;
    }
    function getIteratorBraces(type, tag) {
      if (tag !== `${type} Iterator`) {
        if (tag !== "")
          tag += "] [";
        tag += `${type} Iterator`;
      }
      return [`[${tag}] {`, "}"];
    }
    function getBoxedBase(value, ctx, keys, constructor, tag) {
      let fn;
      let type;
      if (isNumberObject(value)) {
        fn = NumberPrototypeValueOf;
        type = "Number";
      } else if (isStringObject(value)) {
        fn = StringPrototypeValueOf;
        type = "String";
        keys.splice(0, value.length);
      } else if (isBooleanObject(value)) {
        fn = BooleanPrototypeValueOf;
        type = "Boolean";
      } else if (isBigIntObject(value)) {
        fn = BigIntPrototypeValueOf;
        type = "BigInt";
      } else {
        fn = SymbolPrototypeValueOf;
        type = "Symbol";
      }
      let base = `[${type}`;
      if (type !== constructor) {
        if (constructor === null) {
          base += " (null prototype)";
        } else {
          base += ` (${constructor})`;
        }
      }
      base += `: ${formatPrimitive(stylizeNoColor, fn(value), ctx)}]`;
      if (tag !== "" && tag !== constructor) {
        base += ` [${tag}]`;
      }
      if (keys.length !== 0 || ctx.stylize === stylizeNoColor)
        return base;
      return ctx.stylize(base, StringPrototypeToLowerCase(type));
    }
    function getClassBase(value, constructor, tag) {
      const hasName = ObjectPrototypeHasOwnProperty(value, "name");
      const name = hasName && value.name || "(anonymous)";
      let base = `class ${name}`;
      if (constructor !== "Function" && constructor !== null) {
        base += ` [${constructor}]`;
      }
      if (tag !== "" && constructor !== tag) {
        base += ` [${tag}]`;
      }
      if (constructor !== null) {
        const superName = ObjectGetPrototypeOf(value).name;
        if (superName) {
          base += ` extends ${superName}`;
        }
      } else {
        base += " extends [null prototype]";
      }
      return `[${base}]`;
    }
    function getFunctionBase(ctx, value, constructor, tag) {
      const stringified = FunctionPrototypeToString(value);
      if (StringPrototypeStartsWith(stringified, "class") && stringified[stringified.length - 1] === "}") {
        const slice = StringPrototypeSlice(stringified, 5, -1);
        const bracketIndex = StringPrototypeIndexOf(slice, "{");
        if (bracketIndex !== -1 && (!StringPrototypeIncludes(StringPrototypeSlice(slice, 0, bracketIndex), "(") || // Slow path to guarantee that it's indeed a class.
        RegExpPrototypeExec(classRegExp, RegExpPrototypeSymbolReplace(stripCommentsRegExp, slice)) !== null)) {
          return getClassBase(value, constructor, tag);
        }
      }
      let type = "Function";
      if (isGeneratorFunction(value)) {
        type = `Generator${type}`;
      }
      if (isAsyncFunction(value)) {
        type = `Async${type}`;
      }
      let base = `[${type}`;
      if (constructor === null) {
        base += " (null prototype)";
      }
      if (value.name === "") {
        base += " (anonymous)";
      } else {
        base += `: ${typeof value.name === "string" ? value.name : formatValue(ctx, value.name)}`;
      }
      base += "]";
      if (constructor !== type && constructor !== null) {
        base += ` ${constructor}`;
      }
      if (tag !== "" && constructor !== tag) {
        base += ` [${tag}]`;
      }
      return base;
    }
    function identicalSequenceRange(a, b) {
      for (let i = 0; i < a.length - 3; i++) {
        const pos = ArrayPrototypeIndexOf(b, a[i]);
        if (pos !== -1) {
          const rest = b.length - pos;
          if (rest > 3) {
            let len = 1;
            const maxLen = MathMin(a.length - i, rest);
            while (maxLen > len && a[i + len] === b[pos + len]) {
              len++;
            }
            if (len > 3) {
              return [len, i];
            }
          }
        }
      }
      return [0, 0];
    }
    function getDuplicateErrorFrameRanges(frames) {
      const result = [];
      const lineToPositions = new SafeMap();
      for (let i = 0; i < frames.length; i++) {
        const positions = lineToPositions.get(frames[i]);
        if (positions === void 0) {
          lineToPositions.set(frames[i], [i]);
        } else {
          positions[positions.length] = i;
        }
      }
      const minimumDuplicateRange = 3;
      if (frames.length - lineToPositions.size <= minimumDuplicateRange) {
        return result;
      }
      for (let i = 0; i < frames.length - minimumDuplicateRange; i++) {
        const positions = lineToPositions.get(frames[i]);
        if (positions.length === 1 || positions[positions.length - 1] === i) {
          continue;
        }
        const current = positions.indexOf(i) + 1;
        if (current === positions.length) {
          continue;
        }
        let range = positions[positions.length - 1] - i;
        if (range < minimumDuplicateRange) {
          continue;
        }
        let extraSteps;
        if (current + 1 < positions.length) {
          let gcdRange = 0;
          for (let j = current; j < positions.length; j++) {
            let distance = positions[j] - i;
            while (distance !== 0) {
              const remainder = gcdRange % distance;
              if (gcdRange !== 0) {
                extraSteps = extraSteps || new SafeSet();
                extraSteps.add(gcdRange);
              }
              gcdRange = distance;
              distance = remainder;
            }
            if (gcdRange === 1) break;
          }
          range = gcdRange;
          if (extraSteps) {
            extraSteps.delete(range);
            extraSteps = [...extraSteps];
          }
        }
        let maxRange = range;
        let maxDuplicates = 0;
        let duplicateRanges = 0;
        for (let nextStart = i + range; ; nextStart += range) {
          let equalFrames = 0;
          for (let j = 0; j < range; j++) {
            if (frames[i + j] !== frames[nextStart + j]) {
              break;
            }
            equalFrames++;
          }
          if (equalFrames !== range) {
            if (!extraSteps?.length) {
              break;
            }
            if (duplicateRanges !== 0 && maxRange * maxDuplicates < range * duplicateRanges) {
              maxRange = range;
              maxDuplicates = duplicateRanges;
            }
            range = extraSteps.pop();
            nextStart = i;
            duplicateRanges = 0;
            continue;
          }
          duplicateRanges++;
        }
        if (maxDuplicates !== 0 && maxRange * maxDuplicates >= range * duplicateRanges) {
          range = maxRange;
          duplicateRanges = maxDuplicates;
        }
        if (duplicateRanges * range >= 3) {
          result.push(i + range, range, duplicateRanges);
          i += range * (duplicateRanges + 1) - 1;
        }
      }
      return result;
    }
    function getStackString(ctx, error) {
      let stack;
      try {
        stack = error.stack;
      } catch {
      }
      if (stack) {
        if (typeof stack === "string") {
          return stack;
        }
        ctx.seen.push(error);
        ctx.indentationLvl += 4;
        const result = formatValue(ctx, stack);
        ctx.indentationLvl -= 4;
        ctx.seen.pop();
        return `${ErrorPrototypeToString(error)}
    ${result}`;
      }
      return ErrorPrototypeToString(error);
    }
    function getStackFrames(ctx, err, stack) {
      const frames = StringPrototypeSplit(stack, "\n");
      let cause;
      try {
        ({ cause } = err);
      } catch {
      }
      if (cause != null && isError(cause)) {
        const causeStack = getStackString(ctx, cause);
        const causeStackStart = StringPrototypeIndexOf(causeStack, "\n    at");
        if (causeStackStart !== -1) {
          const causeFrames = StringPrototypeSplit(StringPrototypeSlice(causeStack, causeStackStart + 1), "\n");
          const { 0: len, 1: offset } = identicalSequenceRange(frames, causeFrames);
          if (len > 0) {
            const skipped = len - 2;
            const msg = `    ... ${skipped} lines matching cause stack trace ...`;
            frames.splice(offset + 1, skipped, ctx.stylize(msg, "undefined"));
          }
        }
      }
      if (frames.length > 10) {
        const ranges = getDuplicateErrorFrameRanges(frames);
        for (let i = ranges.length - 3; i >= 0; i -= 3) {
          const offset = ranges[i];
          const length = ranges[i + 1];
          const duplicateRanges = ranges[i + 2];
          const msg = `    ... collapsed ${length * duplicateRanges} duplicate lines matching above ` + (duplicateRanges > 1 ? `${length} lines ${duplicateRanges} times...` : "lines ...");
          frames.splice(offset, length * duplicateRanges, ctx.stylize(msg, "undefined"));
        }
      }
      return frames;
    }
    function improveStack(stack, constructor, name, tag) {
      let len = name.length;
      if (typeof name !== "string") {
        stack = StringPrototypeReplace(
          stack,
          `${name}`,
          `${name} [${StringPrototypeSlice(getPrefix(constructor, tag, "Error"), 0, -1)}]`
        );
      }
      if (constructor === null || StringPrototypeEndsWith(name, "Error") && StringPrototypeStartsWith(stack, name) && (stack.length === len || stack[len] === ":" || stack[len] === "\n")) {
        let fallback = "Error";
        if (constructor === null) {
          const start = RegExpPrototypeExec(/^([A-Z][a-z_ A-Z0-9[\]()-]+)(?::|\n {4}at)/, stack) || RegExpPrototypeExec(/^([a-z_A-Z0-9-]*Error)$/, stack);
          fallback = start?.[1] || "";
          len = fallback.length;
          fallback = fallback || "Error";
        }
        const prefix = StringPrototypeSlice(getPrefix(constructor, tag, fallback), 0, -1);
        if (name !== prefix) {
          if (StringPrototypeIncludes(prefix, name)) {
            if (len === 0) {
              stack = `${prefix}: ${stack}`;
            } else {
              stack = `${prefix}${StringPrototypeSlice(stack, len)}`;
            }
          } else {
            stack = `${prefix} [${name}]${StringPrototypeSlice(stack, len)}`;
          }
        }
      }
      return stack;
    }
    function markNodeModules(ctx, line) {
      let tempLine = "";
      let lastPos = 0;
      let searchFrom = 0;
      while (true) {
        const nodeModulePosition = StringPrototypeIndexOf(line, "node_modules", searchFrom);
        if (nodeModulePosition === -1) {
          break;
        }
        const separator = line[nodeModulePosition - 1];
        const after = line[nodeModulePosition + 12];
        if (after !== "/" && after !== "\\" || separator !== "/" && separator !== "\\") {
          searchFrom = nodeModulePosition + 1;
          continue;
        }
        const moduleStart = nodeModulePosition + 13;
        tempLine += StringPrototypeSlice(line, lastPos, moduleStart);
        let moduleEnd = StringPrototypeIndexOf(line, separator, moduleStart);
        if (moduleEnd === -1) {
          moduleEnd = line.length;
        } else if (line[moduleStart] === "@") {
          moduleEnd = StringPrototypeIndexOf(line, separator, moduleEnd + 1);
          if (moduleEnd === -1) {
            moduleEnd = line.length;
          }
        }
        const nodeModule = StringPrototypeSlice(line, moduleStart, moduleEnd);
        tempLine += ctx.stylize(nodeModule, "module");
        lastPos = moduleEnd;
        searchFrom = moduleEnd;
      }
      if (lastPos !== 0) {
        line = tempLine + StringPrototypeSlice(line, lastPos);
      }
      return line;
    }
    function markCwd(ctx, line, workingDirectory) {
      let cwdStartPos = StringPrototypeIndexOf(line, workingDirectory);
      let tempLine = "";
      let cwdLength = workingDirectory.length;
      if (cwdStartPos !== -1) {
        if (StringPrototypeSlice(line, cwdStartPos - 7, cwdStartPos) === "file://") {
          cwdLength += 7;
          cwdStartPos -= 7;
        }
        const start = line[cwdStartPos - 1] === "(" ? cwdStartPos - 1 : cwdStartPos;
        const end = start !== cwdStartPos && StringPrototypeEndsWith(line, ")") ? -1 : line.length;
        const workingDirectoryEndPos = cwdStartPos + cwdLength + 1;
        const cwdSlice = StringPrototypeSlice(line, start, workingDirectoryEndPos);
        tempLine += StringPrototypeSlice(line, 0, start);
        tempLine += ctx.stylize(cwdSlice, "undefined");
        tempLine += StringPrototypeSlice(line, workingDirectoryEndPos, end);
        if (end === -1) {
          tempLine += ctx.stylize(")", "undefined");
        }
      } else {
        tempLine += line;
      }
      return tempLine;
    }
    function safeGetCWD() {
      let workingDirectory;
      try {
        return void 0;
      } catch {
        return;
      }
      return workingDirectory;
    }
    function formatError(err, constructor, tag, ctx, keys) {
      let message, name, stack;
      try {
        stack = getStackString(ctx, err);
      } catch {
        return ObjectPrototypeToString(err);
      }
      let messageIsGetterThatThrows = false;
      try {
        message = err.message;
      } catch {
        messageIsGetterThatThrows = true;
      }
      let nameIsGetterThatThrows = false;
      try {
        name = err.name;
      } catch {
        nameIsGetterThatThrows = true;
      }
      if (!ctx.showHidden && keys.length !== 0) {
        const index = ArrayPrototypeIndexOf(keys, "stack");
        if (index !== -1) {
          ArrayPrototypeSplice(keys, index, 1);
        }
        if (!messageIsGetterThatThrows) {
          const index2 = ArrayPrototypeIndexOf(keys, "message");
          if (index2 !== -1 && (typeof message !== "string" || StringPrototypeIncludes(stack, message))) {
            ArrayPrototypeSplice(keys, index2, 1);
          }
        }
        if (!nameIsGetterThatThrows) {
          const index2 = ArrayPrototypeIndexOf(keys, "name");
          if (index2 !== -1 && (typeof name !== "string" || StringPrototypeIncludes(stack, name))) {
            ArrayPrototypeSplice(keys, index2, 1);
          }
        }
      }
      name = name == null ? "Error" : name;
      if (ObjectPrototypeHasOwnProperty(err, "cause") && (keys.length === 0 || !ArrayPrototypeIncludes(keys, "cause"))) {
        ArrayPrototypePush(keys, "cause");
      }
      try {
        const errors = err.errors;
        if (ArrayIsArray(errors) && ObjectPrototypeHasOwnProperty(err, "errors") && (keys.length === 0 || !ArrayPrototypeIncludes(keys, "errors"))) {
          ArrayPrototypePush(keys, "errors");
        }
      } catch {
      }
      if (ObjectPrototypeHasOwnProperty(err, "error") && (keys.length === 0 || !ArrayPrototypeIncludes(keys, "error"))) {
        ArrayPrototypePush(keys, "error");
      }
      if (ObjectPrototypeHasOwnProperty(err, "suppressed") && (keys.length === 0 || !ArrayPrototypeIncludes(keys, "suppressed"))) {
        ArrayPrototypePush(keys, "suppressed");
      }
      stack = improveStack(stack, constructor, name, tag);
      let pos = message && StringPrototypeIndexOf(stack, message) || -1;
      if (pos !== -1)
        pos += message.length;
      const stackStart = StringPrototypeIndexOf(stack, "\n    at", pos);
      if (stackStart === -1) {
        stack = `[${stack}]`;
      } else {
        let newStack = StringPrototypeSlice(stack, 0, stackStart);
        const stackFramePart = StringPrototypeSlice(stack, stackStart + 1);
        const lines = getStackFrames(ctx, err, stackFramePart);
        if (ctx.colors) {
          const workingDirectory = safeGetCWD();
          let esmWorkingDirectory;
          for (let line of lines) {
            const core = RegExpPrototypeExec(coreModuleRegExp, line);
            if (core !== null && BuiltinModule.exists(core[1])) {
              newStack += `
${ctx.stylize(line, "undefined")}`;
            } else {
              newStack += "\n";
              line = markNodeModules(ctx, line);
              if (workingDirectory !== void 0) {
                let newLine = markCwd(ctx, line, workingDirectory);
                if (newLine === line) {
                  esmWorkingDirectory = esmWorkingDirectory || pathToFileUrlHref(workingDirectory);
                  newLine = markCwd(ctx, line, esmWorkingDirectory);
                }
                line = newLine;
              }
              newStack += line;
            }
          }
        } else {
          newStack += `
${ArrayPrototypeJoin(lines, "\n")}`;
        }
        stack = newStack;
      }
      if (ctx.indentationLvl !== 0) {
        const indentation = StringPrototypeRepeat(" ", ctx.indentationLvl);
        stack = StringPrototypeReplaceAll(stack, "\n", `
${indentation}`);
      }
      return stack;
    }
    function groupArrayElements(ctx, output, value) {
      let totalLength = 0;
      let maxLength = 0;
      let i = 0;
      let outputLength = output.length;
      if (ctx.maxArrayLength < output.length) {
        outputLength--;
      }
      const separatorSpace = 2;
      const dataLen = new Array2(outputLength);
      for (; i < outputLength; i++) {
        const len = getStringWidth(output[i], ctx.colors);
        dataLen[i] = len;
        totalLength += len + separatorSpace;
        if (maxLength < len)
          maxLength = len;
      }
      const actualMax = maxLength + separatorSpace;
      if (actualMax * 3 + ctx.indentationLvl < ctx.breakLength && (totalLength / actualMax > 5 || maxLength <= 6)) {
        const approxCharHeights = 2.5;
        const averageBias = MathSqrt(actualMax - totalLength / output.length);
        const biasedMax = MathMax(actualMax - 3 - averageBias, 1);
        const columns = MathMin(
          // Ideally a square should be drawn. We expect a character to be about 2.5
          // times as high as wide. This is the area formula to calculate a square
          // which contains n rectangles of size `actualMax * approxCharHeights`.
          // Divide that by `actualMax` to receive the correct number of columns.
          // The added bias increases the columns for short entries.
          MathRound(
            MathSqrt(
              approxCharHeights * biasedMax * outputLength
            ) / biasedMax
          ),
          // Do not exceed the breakLength.
          MathFloor((ctx.breakLength - ctx.indentationLvl) / actualMax),
          // Limit array grouping for small `compact` modes as the user requested
          // minimal grouping.
          ctx.compact * 4,
          // Limit the columns to a maximum of fifteen.
          15
        );
        if (columns <= 1) {
          return output;
        }
        const tmp = [];
        const maxLineLength = [];
        for (let i2 = 0; i2 < columns; i2++) {
          let lineMaxLength = 0;
          for (let j = i2; j < output.length; j += columns) {
            if (dataLen[j] > lineMaxLength)
              lineMaxLength = dataLen[j];
          }
          lineMaxLength += separatorSpace;
          maxLineLength[i2] = lineMaxLength;
        }
        let order = StringPrototypePadStart;
        if (value !== void 0) {
          for (let i2 = 0; i2 < output.length; i2++) {
            if (typeof value[i2] !== "number" && typeof value[i2] !== "bigint") {
              order = StringPrototypePadEnd;
              break;
            }
          }
        }
        for (let i2 = 0; i2 < outputLength; i2 += columns) {
          const max = MathMin(i2 + columns, outputLength);
          let str = "";
          let j = i2;
          for (; j < max - 1; j++) {
            const padding = maxLineLength[j - i2] + output[j].length - dataLen[j];
            str += order(`${output[j]}, `, padding, " ");
          }
          if (order === StringPrototypePadStart) {
            const padding = maxLineLength[j - i2] + output[j].length - dataLen[j] - separatorSpace;
            str += StringPrototypePadStart(output[j], padding, " ");
          } else {
            str += output[j];
          }
          ArrayPrototypePush(tmp, str);
        }
        if (ctx.maxArrayLength < output.length) {
          ArrayPrototypePush(tmp, output[outputLength]);
        }
        output = tmp;
      }
      return output;
    }
    function handleMaxCallStackSize(ctx, err, constructorName, indentationLvl) {
      ctx.seen.pop();
      ctx.indentationLvl = indentationLvl;
      return ctx.stylize(
        `[${constructorName}: Inspection interrupted prematurely. Maximum call stack size exceeded.]`,
        "special"
      );
    }
    function addNumericSeparator(integerString) {
      let result = "";
      let i = integerString.length;
      assert(i !== 0);
      const start = integerString[0] === "-" ? 1 : 0;
      for (; i >= start + 4; i -= 3) {
        result = `_${StringPrototypeSlice(integerString, i - 3, i)}${result}`;
      }
      return i === integerString.length ? integerString : `${StringPrototypeSlice(integerString, 0, i)}${result}`;
    }
    function addNumericSeparatorEnd(integerString) {
      let result = "";
      let i = 0;
      for (; i < integerString.length - 3; i += 3) {
        result += `${StringPrototypeSlice(integerString, i, i + 3)}_`;
      }
      return i === 0 ? integerString : `${result}${StringPrototypeSlice(integerString, i)}`;
    }
    var remainingText = (remaining) => `... ${remaining} more item${remaining > 1 ? "s" : ""}`;
    function formatNumber(fn, number, numericSeparator) {
      if (ObjectIs(number, -0)) {
        return fn("-0", "number");
      }
      if (!numericSeparator) {
        return fn(`${number}`, "number");
      }
      const numberString = String2(number);
      const integer = MathTrunc(number);
      if (integer === number) {
        if (!NumberIsFinite(number) || StringPrototypeIncludes(numberString, "e")) {
          return fn(numberString, "number");
        }
        return fn(addNumericSeparator(numberString), "number");
      }
      if (NumberIsNaN(number) || StringPrototypeIncludes(numberString, "e")) {
        return fn(numberString, "number");
      }
      const decimalIndex = StringPrototypeIndexOf(numberString, ".");
      const integerPart = StringPrototypeSlice(numberString, 0, decimalIndex);
      const fractionalPart = StringPrototypeSlice(numberString, decimalIndex + 1);
      return fn(`${addNumericSeparator(integerPart)}.${addNumericSeparatorEnd(fractionalPart)}`, "number");
    }
    function formatBigInt(fn, bigint, numericSeparator) {
      const string = String2(bigint);
      if (!numericSeparator) {
        return fn(`${string}n`, "bigint");
      }
      return fn(`${addNumericSeparator(string)}n`, "bigint");
    }
    function formatPrimitive(fn, value, ctx) {
      if (typeof value === "string") {
        let trailer = "";
        if (value.length > ctx.maxStringLength) {
          const remaining = value.length - ctx.maxStringLength;
          value = StringPrototypeSlice(value, 0, ctx.maxStringLength);
          trailer = `... ${remaining} more character${remaining > 1 ? "s" : ""}`;
        }
        if (ctx.compact !== true && // We do not support handling unicode characters width with
        // the readline getStringWidth function as there are
        // performance implications.
        value.length > kMinLineLength && value.length > ctx.breakLength - ctx.indentationLvl - 4) {
          return ArrayPrototypeJoin(
            ArrayPrototypeMap(
              RegExpPrototypeSymbolSplit(/(?<=\n)/, value),
              (line) => fn(strEscape(line), "string")
            ),
            ` +
${StringPrototypeRepeat(" ", ctx.indentationLvl + 2)}`
          ) + trailer;
        }
        return fn(strEscape(value), "string") + trailer;
      }
      if (typeof value === "number")
        return formatNumber(fn, value, ctx.numericSeparator);
      if (typeof value === "bigint")
        return formatBigInt(fn, value, ctx.numericSeparator);
      if (typeof value === "boolean")
        return fn(`${value}`, "boolean");
      if (typeof value === "undefined")
        return fn("undefined", "undefined");
      return fn(SymbolPrototypeToString(value), "symbol");
    }
    function formatNamespaceObject(keys, ctx, value, recurseTimes) {
      const output = new Array2(keys.length);
      for (let i = 0; i < keys.length; i++) {
        try {
          output[i] = formatProperty(
            ctx,
            value,
            recurseTimes,
            keys[i],
            kObjectType
          );
        } catch (err) {
          assert(isNativeError(err) && err.name === "ReferenceError");
          const tmp = { [keys[i]]: "" };
          output[i] = formatProperty(ctx, tmp, recurseTimes, keys[i], kObjectType);
          const pos = StringPrototypeLastIndexOf(output[i], " ");
          output[i] = StringPrototypeSlice(output[i], 0, pos + 1) + ctx.stylize("<uninitialized>", "special");
        }
      }
      keys.length = 0;
      return output;
    }
    function formatSpecialArray(ctx, value, recurseTimes, maxLength, output, i) {
      const keys = ObjectKeys(value);
      let index = i;
      for (; i < keys.length && output.length < maxLength; i++) {
        const key = keys[i];
        const tmp = +key;
        if (tmp > 2 ** 32 - 2) {
          break;
        }
        if (`${index}` !== key) {
          if (RegExpPrototypeExec(numberRegExp, key) === null) {
            break;
          }
          const emptyItems = tmp - index;
          const ending = emptyItems > 1 ? "s" : "";
          const message = `<${emptyItems} empty item${ending}>`;
          ArrayPrototypePush(output, ctx.stylize(message, "undefined"));
          index = tmp;
          if (output.length === maxLength) {
            break;
          }
        }
        ArrayPrototypePush(output, formatProperty(ctx, value, recurseTimes, key, kArrayType));
        index++;
      }
      const remaining = value.length - index;
      if (output.length !== maxLength) {
        if (remaining > 0) {
          const ending = remaining > 1 ? "s" : "";
          const message = `<${remaining} empty item${ending}>`;
          ArrayPrototypePush(output, ctx.stylize(message, "undefined"));
        }
      } else if (remaining > 0) {
        ArrayPrototypePush(output, remainingText(remaining));
      }
      return output;
    }
    function formatArrayBuffer(ctx, value) {
      let buffer;
      try {
        buffer = new Uint8Array2(value);
      } catch {
        return [ctx.stylize("(detached)", "special")];
      }
      if (hexSlice === void 0)
        hexSlice = uncurryThis(require_buffer().Buffer.prototype.hexSlice);
      const rawString = hexSlice(buffer, 0, MathMin(ctx.maxArrayLength, buffer.length));
      let str = "";
      let i = 0;
      for (; i < rawString.length - 2; i += 2) {
        str += `${rawString[i]}${rawString[i + 1]} `;
      }
      if (rawString.length > 0) {
        str += `${rawString[i]}${rawString[i + 1]}`;
      }
      const remaining = buffer.length - ctx.maxArrayLength;
      if (remaining > 0)
        str += ` ... ${remaining} more byte${remaining > 1 ? "s" : ""}`;
      return [`${ctx.stylize("[Uint8Contents]", "special")}: <${str}>`];
    }
    function formatArray(ctx, value, recurseTimes) {
      const valLen = value.length;
      const len = MathMin(MathMax(0, ctx.maxArrayLength), valLen);
      const remaining = valLen - len;
      const output = [];
      for (let i = 0; i < len; i++) {
        const desc = ObjectGetOwnPropertyDescriptor(value, i);
        if (desc === void 0) {
          return formatSpecialArray(ctx, value, recurseTimes, len, output, i);
        }
        ArrayPrototypePush(output, formatProperty(ctx, value, recurseTimes, i, kArrayType, desc));
      }
      if (remaining > 0) {
        ArrayPrototypePush(output, remainingText(remaining));
      }
      return output;
    }
    function formatTypedArray(value, length, ctx) {
      const maxLength = MathMin(MathMax(0, ctx.maxArrayLength), length);
      const remaining = value.length - maxLength;
      const output = new Array2(maxLength);
      const elementFormatter = value.length > 0 && typeof value[0] === "number" ? formatNumber : formatBigInt;
      for (let i = 0; i < maxLength; ++i) {
        output[i] = elementFormatter(ctx.stylize, value[i], ctx.numericSeparator);
      }
      if (remaining > 0) {
        output[maxLength] = remainingText(remaining);
      }
      return output;
    }
    function formatSet(value, ctx, ignored, recurseTimes) {
      const length = value.size;
      const maxLength = MathMin(MathMax(0, ctx.maxArrayLength), length);
      const remaining = length - maxLength;
      const output = [];
      ctx.indentationLvl += 2;
      let i = 0;
      for (const v of value) {
        if (i >= maxLength) break;
        ArrayPrototypePush(output, formatValue(ctx, v, recurseTimes));
        i++;
      }
      if (remaining > 0) {
        ArrayPrototypePush(output, remainingText(remaining));
      }
      ctx.indentationLvl -= 2;
      return output;
    }
    function formatMap(value, ctx, ignored, recurseTimes) {
      const length = value.size;
      const maxLength = MathMin(MathMax(0, ctx.maxArrayLength), length);
      const remaining = length - maxLength;
      const output = [];
      ctx.indentationLvl += 2;
      let i = 0;
      for (const { 0: k, 1: v } of value) {
        if (i >= maxLength) break;
        ArrayPrototypePush(
          output,
          `${formatValue(ctx, k, recurseTimes)} => ${formatValue(ctx, v, recurseTimes)}`
        );
        i++;
      }
      if (remaining > 0) {
        ArrayPrototypePush(output, remainingText(remaining));
      }
      ctx.indentationLvl -= 2;
      return output;
    }
    function formatSetIterInner(ctx, recurseTimes, entries, state) {
      const maxArrayLength = MathMax(ctx.maxArrayLength, 0);
      const maxLength = MathMin(maxArrayLength, entries.length);
      const output = new Array2(maxLength);
      ctx.indentationLvl += 2;
      for (let i = 0; i < maxLength; i++) {
        output[i] = formatValue(ctx, entries[i], recurseTimes);
      }
      ctx.indentationLvl -= 2;
      if (state === kWeak && !ctx.sorted) {
        ArrayPrototypeSort(output);
      }
      const remaining = entries.length - maxLength;
      if (remaining > 0) {
        ArrayPrototypePush(output, remainingText(remaining));
      }
      return output;
    }
    function formatMapIterInner(ctx, recurseTimes, entries, state) {
      const maxArrayLength = MathMax(ctx.maxArrayLength, 0);
      const len = entries.length / 2;
      const remaining = len - maxArrayLength;
      const maxLength = MathMin(maxArrayLength, len);
      const output = new Array2(maxLength);
      let i = 0;
      ctx.indentationLvl += 2;
      if (state === kWeak) {
        for (; i < maxLength; i++) {
          const pos = i * 2;
          output[i] = `${formatValue(ctx, entries[pos], recurseTimes)} => ${formatValue(ctx, entries[pos + 1], recurseTimes)}`;
        }
        if (!ctx.sorted)
          ArrayPrototypeSort(output);
      } else {
        for (; i < maxLength; i++) {
          const pos = i * 2;
          const res = [
            formatValue(ctx, entries[pos], recurseTimes),
            formatValue(ctx, entries[pos + 1], recurseTimes)
          ];
          output[i] = reduceToSingleString(
            ctx,
            res,
            "",
            ["[", "]"],
            kArrayExtrasType,
            recurseTimes
          );
        }
      }
      ctx.indentationLvl -= 2;
      if (remaining > 0) {
        ArrayPrototypePush(output, remainingText(remaining));
      }
      return output;
    }
    function formatWeakCollection(ctx) {
      return [ctx.stylize("<items unknown>", "special")];
    }
    function formatWeakSet(ctx, value, recurseTimes) {
      const entries = previewEntries(value);
      return formatSetIterInner(ctx, recurseTimes, entries, kWeak);
    }
    function formatWeakMap(ctx, value, recurseTimes) {
      const entries = previewEntries(value);
      return formatMapIterInner(ctx, recurseTimes, entries, kWeak);
    }
    function formatIterator(braces, ctx, value, recurseTimes) {
      const { 0: entries, 1: isKeyValue } = previewEntries(value, true);
      if (isKeyValue) {
        braces[0] = RegExpPrototypeSymbolReplace(/ Iterator] {$/, braces[0], " Entries] {");
        return formatMapIterInner(ctx, recurseTimes, entries, kMapEntries);
      }
      return formatSetIterInner(ctx, recurseTimes, entries, kIterator);
    }
    function formatPromise(ctx, value, recurseTimes) {
      let output;
      const { 0: state, 1: result } = getPromiseDetails(value);
      if (state === kPending) {
        output = [ctx.stylize("<pending>", "special")];
      } else {
        ctx.indentationLvl += 2;
        const str = formatValue(ctx, result, recurseTimes);
        ctx.indentationLvl -= 2;
        output = [
          state === kRejected ? `${ctx.stylize("<rejected>", "special")} ${str}` : str
        ];
      }
      return output;
    }
    function formatExtraProperties(ctx, value, recurseTimes, key, typedArray) {
      const extraValue = value[key];
      ctx.indentationLvl += 2;
      const str = formatValue(ctx, extraValue, recurseTimes, typedArray);
      ctx.indentationLvl -= 2;
      const name = ctx.stylize(`[${key}]`, "string");
      return `${name}: ${str}`;
    }
    function formatProperty(ctx, value, recurseTimes, key, type, desc, original = value) {
      let name, str;
      let extra = " ";
      desc = desc || ObjectGetOwnPropertyDescriptor(value, key);
      if (desc.value !== void 0) {
        const diff = ctx.compact !== true || type !== kObjectType ? 2 : 3;
        ctx.indentationLvl += diff;
        str = formatValue(ctx, desc.value, recurseTimes);
        if (diff === 3 && ctx.breakLength < getStringWidth(str, ctx.colors)) {
          extra = `
${StringPrototypeRepeat(" ", ctx.indentationLvl)}`;
        }
        ctx.indentationLvl -= diff;
      } else if (desc.get !== void 0) {
        const label = desc.set !== void 0 ? "Getter/Setter" : "Getter";
        const s = ctx.stylize;
        const sp = "special";
        if (ctx.getters && (ctx.getters === true || ctx.getters === "get" && desc.set === void 0 || ctx.getters === "set" && desc.set !== void 0)) {
          ctx.indentationLvl += 2;
          try {
            const tmp = FunctionPrototypeCall(desc.get, original);
            if (tmp === null) {
              str = `${s(`[${label}:`, sp)} ${s("null", "null")}${s("]", sp)}`;
            } else if (typeof tmp === "object" || typeof tmp === "function") {
              str = `${s(`[${label}]`, sp)} ${formatValue(ctx, tmp, recurseTimes)}`;
            } else {
              const primitive = formatPrimitive(s, tmp, ctx);
              str = `${s(`[${label}:`, sp)} ${primitive}${s("]", sp)}`;
            }
          } catch (err) {
            const message = `<Inspection threw (${formatValue(ctx, err, recurseTimes)})>`;
            str = `${s(`[${label}:`, sp)} ${message}${s("]", sp)}`;
          }
          ctx.indentationLvl -= 2;
        } else {
          str = ctx.stylize(`[${label}]`, sp);
        }
      } else if (desc.set !== void 0) {
        str = ctx.stylize("[Setter]", "special");
      } else {
        str = ctx.stylize("undefined", "undefined");
      }
      if (type === kArrayType) {
        return str;
      }
      if (typeof key === "symbol") {
        const tmp = RegExpPrototypeSymbolReplace(
          strEscapeSequencesReplacer,
          SymbolPrototypeToString(key),
          escapeFn
        );
        name = ctx.stylize(tmp, "symbol");
      } else if (RegExpPrototypeExec(keyStrRegExp, key) !== null) {
        name = key === "__proto__" ? "['__proto__']" : ctx.stylize(key, "name");
      } else {
        name = ctx.stylize(strEscape(key), "string");
      }
      if (desc.enumerable === false) {
        name = `[${name}]`;
      }
      return `${name}:${extra}${str}`;
    }
    function isBelowBreakLength(ctx, output, start, base) {
      if (ctx.breakLength === Infinity) {
        if (base !== "" && StringPrototypeIncludes(base, "\n")) return false;
        for (let i = 0; i < output.length; i++) {
          if (typeof output[i] === "string" && StringPrototypeIncludes(output[i], "\n")) return false;
        }
        return true;
      }
      let totalLength = output.length + start;
      if (totalLength + output.length > ctx.breakLength)
        return false;
      for (let i = 0; i < output.length; i++) {
        if (ctx.colors) {
          totalLength += removeColors(output[i]).length;
        } else {
          totalLength += output[i].length;
        }
        if (totalLength > ctx.breakLength) {
          return false;
        }
      }
      return base === "" || !StringPrototypeIncludes(base, "\n");
    }
    function reduceToSingleString(ctx, output, base, braces, extrasType, recurseTimes, value) {
      if (ctx.compact !== true) {
        if (typeof ctx.compact === "number" && ctx.compact >= 1) {
          const entries = output.length;
          if (extrasType === kArrayExtrasType && entries > 6) {
            output = groupArrayElements(ctx, output, value);
          }
          if (ctx.currentDepth - recurseTimes < ctx.compact && entries === output.length) {
            const start = output.length + ctx.indentationLvl + braces[0].length + base.length + 10;
            if (isBelowBreakLength(ctx, output, start, base)) {
              const joinedOutput = join(output, ", ");
              if (!StringPrototypeIncludes(joinedOutput, "\n")) {
                return `${base ? `${base} ` : ""}${braces[0]} ${joinedOutput} ${braces[1]}`;
              }
            }
          }
        }
        const indentation2 = `
${StringPrototypeRepeat(" ", ctx.indentationLvl)}`;
        return `${base ? `${base} ` : ""}${braces[0]}${indentation2}  ${join(output, `,${indentation2}  `)}${indentation2}${braces[1]}`;
      }
      if (isBelowBreakLength(ctx, output, 0, base)) {
        return `${braces[0]}${base ? ` ${base}` : ""} ${join(output, ", ")} ` + braces[1];
      }
      const indentation = StringPrototypeRepeat(" ", ctx.indentationLvl);
      const ln = base === "" && braces[0].length === 1 ? " " : `${base ? ` ${base}` : ""}
${indentation}  `;
      return `${braces[0]}${ln}${join(output, `,
${indentation}  `)} ${braces[1]}`;
    }
    function hasBuiltInToString(value) {
      const getFullProxy = false;
      const proxyTarget = getProxyDetails(value, getFullProxy);
      if (proxyTarget !== void 0) {
        if (proxyTarget === null) {
          return true;
        }
        return hasBuiltInToString(proxyTarget);
      }
      let hasOwnToString = ObjectPrototypeHasOwnProperty;
      let hasOwnToPrimitive = ObjectPrototypeHasOwnProperty;
      if (typeof value.toString !== "function") {
        if (typeof value[SymbolToPrimitive] !== "function") {
          return true;
        } else if (ObjectPrototypeHasOwnProperty(value, SymbolToPrimitive)) {
          return false;
        }
        hasOwnToString = returnFalse;
      } else if (ObjectPrototypeHasOwnProperty(value, "toString")) {
        return false;
      } else if (typeof value[SymbolToPrimitive] !== "function") {
        hasOwnToPrimitive = returnFalse;
      } else if (ObjectPrototypeHasOwnProperty(value, SymbolToPrimitive)) {
        return false;
      }
      let pointer = value;
      do {
        pointer = ObjectGetPrototypeOf(pointer);
      } while (!hasOwnToString(pointer, "toString") && !hasOwnToPrimitive(pointer, SymbolToPrimitive));
      const descriptor = ObjectGetOwnPropertyDescriptor(pointer, "constructor");
      return descriptor !== void 0 && typeof descriptor.value === "function" && builtInObjects.has(descriptor.value.name);
    }
    function returnFalse() {
      return false;
    }
    var firstErrorLine = (error) => StringPrototypeSplit(error.message, "\n", 1)[0];
    var CIRCULAR_ERROR_MESSAGE;
    function tryStringify(arg) {
      try {
        return JSONStringify(arg);
      } catch (err) {
        if (!CIRCULAR_ERROR_MESSAGE) {
          try {
            const a = {};
            a.a = a;
            JSONStringify(a);
          } catch (circularError) {
            CIRCULAR_ERROR_MESSAGE = firstErrorLine(circularError);
          }
        }
        if (err.name === "TypeError" && firstErrorLine(err) === CIRCULAR_ERROR_MESSAGE) {
          return "[Circular]";
        }
        throw err;
      }
    }
    function format2(...args) {
      return formatWithOptionsInternal(void 0, args);
    }
    function formatWithOptions2(inspectOptions, ...args) {
      validateObject(inspectOptions, "inspectOptions", kValidateObjectAllowArray);
      return formatWithOptionsInternal(inspectOptions, args);
    }
    function formatNumberNoColor(number, options) {
      return formatNumber(
        stylizeNoColor,
        number,
        options?.numericSeparator ?? inspectDefaultOptions.numericSeparator
      );
    }
    function formatBigIntNoColor(bigint, options) {
      return formatBigInt(
        stylizeNoColor,
        bigint,
        options?.numericSeparator ?? inspectDefaultOptions.numericSeparator
      );
    }
    function formatWithOptionsInternal(inspectOptions, args) {
      const first = args[0];
      let a = 0;
      let str = "";
      let join2 = "";
      if (typeof first === "string") {
        if (args.length === 1) {
          return first;
        }
        let tempStr;
        let lastPos = 0;
        for (let i = 0; i < first.length - 1; i++) {
          if (StringPrototypeCharCodeAt(first, i) === 37) {
            const nextChar = StringPrototypeCharCodeAt(first, ++i);
            if (a + 1 !== args.length) {
              switch (nextChar) {
                case 115: {
                  const tempArg = args[++a];
                  if (typeof tempArg === "number") {
                    tempStr = formatNumberNoColor(tempArg, inspectOptions);
                  } else if (typeof tempArg === "bigint") {
                    tempStr = formatBigIntNoColor(tempArg, inspectOptions);
                  } else if (typeof tempArg !== "object" || tempArg === null || !hasBuiltInToString(tempArg)) {
                    tempStr = String2(tempArg);
                  } else {
                    tempStr = inspect2(tempArg, {
                      ...inspectOptions,
                      compact: 3,
                      colors: false,
                      depth: 0
                    });
                  }
                  break;
                }
                case 106:
                  tempStr = tryStringify(args[++a]);
                  break;
                case 100: {
                  const tempNum = args[++a];
                  if (typeof tempNum === "bigint") {
                    tempStr = formatBigIntNoColor(tempNum, inspectOptions);
                  } else if (typeof tempNum === "symbol") {
                    tempStr = "NaN";
                  } else {
                    tempStr = formatNumberNoColor(Number(tempNum), inspectOptions);
                  }
                  break;
                }
                case 79:
                  tempStr = inspect2(args[++a], inspectOptions);
                  break;
                case 111:
                  tempStr = inspect2(args[++a], {
                    ...inspectOptions,
                    showHidden: true,
                    showProxy: true,
                    depth: 4
                  });
                  break;
                case 105: {
                  const tempInteger = args[++a];
                  if (typeof tempInteger === "bigint") {
                    tempStr = formatBigIntNoColor(tempInteger, inspectOptions);
                  } else if (typeof tempInteger === "symbol") {
                    tempStr = "NaN";
                  } else {
                    tempStr = formatNumberNoColor(
                      NumberParseInt(tempInteger),
                      inspectOptions
                    );
                  }
                  break;
                }
                case 102: {
                  const tempFloat = args[++a];
                  if (typeof tempFloat === "symbol") {
                    tempStr = "NaN";
                  } else {
                    tempStr = formatNumberNoColor(
                      NumberParseFloat(tempFloat),
                      inspectOptions
                    );
                  }
                  break;
                }
                case 99:
                  a += 1;
                  tempStr = "";
                  break;
                case 37:
                  str += StringPrototypeSlice(first, lastPos, i);
                  lastPos = i + 1;
                  continue;
                default:
                  continue;
              }
              if (lastPos !== i - 1) {
                str += StringPrototypeSlice(first, lastPos, i - 1);
              }
              str += tempStr;
              lastPos = i + 1;
            } else if (nextChar === 37) {
              str += StringPrototypeSlice(first, lastPos, i);
              lastPos = i + 1;
            }
          }
        }
        if (lastPos !== 0) {
          a++;
          join2 = " ";
          if (lastPos < first.length) {
            str += StringPrototypeSlice(first, lastPos);
          }
        }
      }
      while (a < args.length) {
        const value = args[a];
        str += join2;
        str += typeof value !== "string" ? inspect2(value, inspectOptions) : value;
        join2 = " ";
        a++;
      }
      return str;
    }
    function isZeroWidthCodePoint(code) {
      return code <= 31 || // C0 control codes
      code >= 127 && code <= 159 || // C1 control codes
      code >= 768 && code <= 879 || // Combining Diacritical Marks
      code >= 8203 && code <= 8207 || // Modifying Invisible Characters
      // Combining Diacritical Marks for Symbols
      code >= 8400 && code <= 8447 || code >= 65024 && code <= 65039 || // Variation Selectors
      code >= 65056 && code <= 65071 || // Combining Half Marks
      code >= 917760 && code <= 917999;
    }
    if (internalBinding("config").hasIntl) {
      assert(false);
    } else {
      getStringWidth = function getStringWidth2(str, removeControlChars = true) {
        let width = 0;
        if (removeControlChars)
          str = stripVTControlCharacters(str);
        str = StringPrototypeNormalize(str, "NFC");
        for (const char of new SafeStringIterator(str)) {
          const code = StringPrototypeCodePointAt(char, 0);
          if (isFullWidthCodePoint(code)) {
            width += 2;
          } else if (!isZeroWidthCodePoint(code)) {
            width++;
          }
        }
        return width;
      };
      const isFullWidthCodePoint = (code) => {
        return code >= 4352 && (code <= 4447 || // Hangul Jamo
        code === 9001 || // LEFT-POINTING ANGLE BRACKET
        code === 9002 || // RIGHT-POINTING ANGLE BRACKET
        // CJK Radicals Supplement .. Enclosed CJK Letters and Months
        code >= 11904 && code <= 12871 && code !== 12351 || // Enclosed CJK Letters and Months .. CJK Unified Ideographs Extension A
        code >= 12880 && code <= 19903 || // CJK Unified Ideographs .. Yi Radicals
        code >= 19968 && code <= 42182 || // Hangul Jamo Extended-A
        code >= 43360 && code <= 43388 || // Hangul Syllables
        code >= 44032 && code <= 55203 || // CJK Compatibility Ideographs
        code >= 63744 && code <= 64255 || // Vertical Forms
        code >= 65040 && code <= 65049 || // CJK Compatibility Forms .. Small Form Variants
        code >= 65072 && code <= 65131 || // Halfwidth and Fullwidth Forms
        code >= 65281 && code <= 65376 || code >= 65504 && code <= 65510 || // Kana Supplement
        code >= 110592 && code <= 110593 || // Enclosed Ideographic Supplement
        code >= 127488 && code <= 127569 || // Miscellaneous Symbols and Pictographs 0x1f300 - 0x1f5ff
        // Emoticons 0x1f600 - 0x1f64f
        code >= 127744 && code <= 128591 || // CJK Unified Ideographs Extension B .. Tertiary Ideographic Plane
        code >= 131072 && code <= 262141);
      };
    }
    function stripVTControlCharacters(str) {
      validateString(str, "str");
      if (StringPrototypeIndexOf(str, "\x1B") === -1 && StringPrototypeIndexOf(str, "") === -1)
        return str;
      return RegExpPrototypeSymbolReplace(ansi, str, "");
    }
    var entities = {
      34: "&quot;",
      38: "&amp;",
      39: "&apos;",
      60: "&lt;",
      62: "&gt;",
      160: "&nbsp;"
    };
    function escapeHTML(str) {
      return str.replace(
        // eslint-disable-next-line no-control-regex
        /[\u0000-\u002F\u003A-\u0040\u005B-\u0060\u007B-\u00FF]/g,
        (c) => {
          const code = String2(c.charCodeAt(0));
          const ent = entities[code];
          return ent || "&#" + code + ";";
        }
      );
    }
    module.exports = {
      identicalSequenceRange,
      inspect: inspect2,
      inspectDefaultOptions,
      format: format2,
      formatWithOptions: formatWithOptions2,
      getStringWidth,
      stripVTControlCharacters,
      isZeroWidthCodePoint,
      stylizeWithColor,
      stylizeWithHTML(str, styleType) {
        const style = inspect2.styles[styleType];
        if (style !== void 0) {
          return `<span style="color:${style};">${escapeHTML(str)}</span>`;
        }
        return escapeHTML(str);
      },
      // eslint-disable-next-line node-core/prefer-primordials
      Proxy: Proxy2
    };
  }
});

// node-inspect-entry.mjs
var import_inspect = __toESM(require_inspect(), 1);
var { format, formatWithOptions, inspect } = import_inspect.default;
export {
  format,
  formatWithOptions,
  inspect
};
