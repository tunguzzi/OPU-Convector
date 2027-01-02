export WINEPREFIX=/workspace/work/v2/wineprefix
export WINESERVER=/workspace/work/root/usr/lib/wine/wineserver64
export WINEDLLPATH=/workspace/work/root/usr/lib/x86_64-linux-gnu/wine
export WINEDEBUG=-all,err+module
export XDG_CACHE_HOME=/workspace/work/cache
export WINEDLLOVERRIDES='mshtml='
export DISPLAY=:96
exec ../root/usr/lib/wine/wine64 "$@"
