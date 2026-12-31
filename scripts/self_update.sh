#!/bin/sh

parent_pid=__OMNIPACK_PARENT_PID__
log_path=__OMNIPACK_LOG_PATH__
script_path=$0
trap 'rm -f "$script_path"' 0
exec >>"$log_path" 2>&1

printf 'Waiting for OmniPack process %s to exit.\n' "$parent_pid"
while kill -0 "$parent_pid" 2>/dev/null; do
    sleep 0.2
done

printf '%s\n' 'OmniPack exited; running deferred update.'
__OMNIPACK_UPDATE_COMMANDS__

printf '%s\n' 'Update completed; restarting OmniPack.'
if [ ! -x __OMNIPACK_RESTART_EXECUTABLE__ ]; then
    printf 'Restart executable is unavailable: %s\n' __OMNIPACK_RESTART_EXECUTABLE__
    if command -v open >/dev/null 2>&1; then
        open "$log_path" >/dev/null 2>&1 || true
    elif command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$log_path" >/dev/null 2>&1 || true
    fi
    exit 1
fi

nohup __OMNIPACK_RESTART_COMMAND__ >/dev/null 2>&1 </dev/null &
