# Configure C feature checks with the same target flags as cooperative guest code.
set(CMAKE_C_FLAGS_INIT "-matomics -mbulk-memory -pthread -fno-lto")
list(APPEND CMAKE_TRY_COMPILE_PLATFORM_VARIABLES LSF_C_FEATURE_WASM_TOOLS)
set(CMAKE_USER_MAKE_RULES_OVERRIDE_C "${CMAKE_CURRENT_LIST_DIR}/cooperative_feature_compile.cmake")
