set -eu
export XDG_CACHE_HOME=/workspace/work/cache
export LD_LIBRARY_PATH=/workspace/work/root/usr/lib
export MONO_CFG_DIR=/workspace/work/root/etc
export DISPLAY=:94
mono=../root/usr/bin/mono-sgen
compile() {
 "$mono" ../root/usr/lib/mono/4.5/mcs.exe -nostdlib -noconfig -r:net45/mscorlib.dll -r:net45/System.dll -r:net45/System.Core.dll -r:net45/System.Drawing.dll -r:net45/System.Windows.Forms.dll -resource:mark.png,mark.png -resource:wide.png,wide.png -resource:runtime.gz -win32icon:opu.ico -optimize+ -target:winexe -platform:x64 Processor.cs Session.cs Layout.cs Dialogs.cs Window.cs Wide.cs PrintDialogs.cs Workspaces.cs Studio.cs Dimensions.cs EmptyCards.cs RollEdition.cs Seams.cs SheetFit.cs Press.cs Motion.cs Tools.cs Orders.cs Viewers.cs Ink.cs Mixed.cs "$@"
}
if [ ! -f runtime.gz ] || [ -n "$(find runtime -type f -newer runtime.gz -print -quit)" ]; then python3 bundle.py; fi
compile -out:OPU-0.93.3.exe
if [ -n "${CHECK:-}" ]; then compile -define:UNIX_TEST -out:CheckUI.exe; fi
