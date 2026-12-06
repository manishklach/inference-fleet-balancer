foreach(threads IN ITEMS 1 4)
    execute_process(COMMAND "${EXE}" --study --threads ${threads} --details
        OUTPUT_VARIABLE output COMMAND_ERROR_IS_FATAL ANY)
    if(threads EQUAL 1)
        set(reference "${output}")
    elseif(NOT output STREQUAL reference)
        message(FATAL_ERROR "Serial and parallel study records differ")
    endif()
endforeach()
