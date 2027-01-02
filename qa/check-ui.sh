#!/bin/bash
set -eu
export DISPLAY=${DISPLAY:-:96}
cd "$(dirname "$0")/.."
if [ -x ../root/usr/bin/mono-sgen ]; then
  export MONO_CFG_DIR="$PWD/../root/etc"
  export LD_LIBRARY_PATH="$PWD/../root/usr/lib"
  export XDG_CACHE_HOME="$PWD/../cache"
  mono=../root/usr/bin/mono-sgen
  compiler=("$mono" ../root/usr/lib/mono/4.5/mcs.exe)
else
  mono=mono
  compiler=(mcs)
fi
if [ "$#" -eq 0 ]; then set -- OrderCheck Screen95 MotionCheck; fi
for check in "$@"; do
  "${compiler[@]}" -nostdlib -noconfig -langversion:5 -r:net45/mscorlib.dll -r:net45/System.dll -r:net45/System.Core.dll -r:net45/System.Drawing.dll -r:net45/System.Windows.Forms.dll -resource:mark.png,mark.png -resource:wide.png,wide.png -optimize+ -target:exe -platform:x64 ./*.cs qa/$check.cs -main:$check -out:/tmp/$check.exe
  "$mono" /tmp/$check.exe
done
