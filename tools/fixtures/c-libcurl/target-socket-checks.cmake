# CheckFunctionExists declares char poll(void), which conflicts with the
# captured SDK prototype. Link the upstream feature check with poll's real ABI.
get_property(_lsf_try GLOBAL PROPERTY IN_TRY_COMPILE)
if(NOT _lsf_try AND DEFINED LSF_C_FEATURE_KIT)
  include(CheckSymbolExists)
  check_symbol_exists(poll "poll.h" HAVE_POLL)
endif()
unset(_lsf_try)
