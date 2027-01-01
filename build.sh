#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
if [ -x ../root/usr/bin/mono-sgen ] && [ -f ../root/usr/lib/mono/4.5/mcs.exe ]; then
  export XDG_CACHE_HOME="$PWD/../cache"
  export LD_LIBRARY_PATH="$PWD/../root/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  export MONO_CFG_DIR="$PWD/../root/etc"
  compiler=(../root/usr/bin/mono-sgen ../root/usr/lib/mono/4.5/mcs.exe)
else
  compiler=(mcs)
fi
compile() {
  "${compiler[@]}" -nostdlib -noconfig -langversion:5 \
    -r:net45/mscorlib.dll -r:net45/System.dll -r:net45/System.Core.dll \
    -r:net45/System.Drawing.dll -r:net45/System.Windows.Forms.dll \
    -resource:mark.png,mark.png -resource:wide.png,wide.png -resource:runtime.gz \
    -win32icon:opu.ico -optimize+ -target:winexe -platform:x64 ./*.cs "$@"
}
python3 -B bundle.py
compile -out:OPU-0.93.3.exe
if [ -n "${CHECK:-}" ]; then compile -define:UNIX_TEST -out:CheckUI.exe; fi
