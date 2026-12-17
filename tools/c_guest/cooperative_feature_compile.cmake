# Validate the actual feature probe object before the separate WASI command CRT is linked.
if(NOT IS_ABSOLUTE "${LSF_C_FEATURE_WASM_TOOLS}" OR NOT EXISTS "${LSF_C_FEATURE_WASM_TOOLS}")
  message(FATAL_ERROR "The cooperative C toolchain requires the captured wasm-tools validator")
endif()
set(CMAKE_C_COMPILE_OBJECT
    "<CMAKE_C_COMPILER> <DEFINES> <INCLUDES> <FLAGS> -o <OBJECT> -c <SOURCE>"
    "\"${LSF_C_FEATURE_WASM_TOOLS}\" validate --features=-threads <OBJECT>")
