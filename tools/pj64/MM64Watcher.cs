// Minigame Master 64 playtest watcher (compiled at run time by mm64_playtest.ps1
// with PowerShell's Add-Type, so it is plain C# 5 with no NuGet packages).
//
// It runs next to Project64 3.0.x and keeps everything needed to debug a
// playtest on disk while it happens, so a Project64 error box or crash loses
// nothing:
//   * the frame-by-frame state that tools/pj64/mm64_capture.js streams over a
//     loopback socket (127.0.0.1 only),
//   * incidents (error box, stall, frozen picture, your marks): console RAM read
//     straight from Project64's process memory, a minidump of Project64, the
//     last 30 s of screenshots, the last 60 s of sound, registers from the
//     script, a savestate when the CPU still runs,
//   * a pad log (XInput), a screenshot every 10 s, RAM snapshots every 30 s
//     and a savestate every 2 minutes.
// Everything stays in the run folder on this computer.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace MM64
{
    public class WatcherOptions
    {
        public string RunDir;
        public string Pj64Exe;
        public string Pj64Dir;
        public string ScriptName = "mm64_capture.js";
        public string RomPath;
        public string[] SaveDirs = new string[0];
        public int Port;
        public string Token;
        public bool AutoStart = true;          // open Scripts, run the script, open the ROM
        public bool AudioRing = true;          // keep the last 60 s of sound in memory
        public bool FullDumps = true;          // full-memory minidump on error boxes (max 2)
        public int SnapshotSeconds = 30;
        public int SavestateSeconds = 180;
        public int TimelineShotSeconds = 10;
        public int RingFps = 5;
        public int RingSeconds = 30;
        public int StallSeconds = 4;
    }

    // ------------------------------------------------------------------ Win32
    static class W
    {
        public const uint WM_COMMAND = 0x0111, WM_GETTEXT = 0x000D, WM_GETTEXTLENGTH = 0x000E, BM_CLICK = 0x00F5;
        public const uint LVM_GETITEMCOUNT = 0x1004, LVM_SETITEMSTATE = 0x102B, LVM_GETITEMTEXTW = 0x1073;
        public const uint PROCESS_QUERY_INFORMATION = 0x0400, PROCESS_VM_READ = 0x0010, PROCESS_VM_OPERATION = 0x0008,
                          PROCESS_VM_WRITE = 0x0020, PROCESS_DUP_HANDLE = 0x0040;
        public const uint MEM_COMMIT = 0x1000, MEM_RESERVE = 0x2000, MEM_RELEASE = 0x8000, PAGE_READWRITE = 0x04;
        public const uint MF_BYCOMMAND = 0x0000, MF_GRAYED = 0x0001, MF_DISABLED = 0x0002;

        public delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);
        [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr lParam);
        [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr parent, EnumProc cb, IntPtr lParam);
        [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
        [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
        [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
        [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hWnd);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr hWnd, StringBuilder sb, int max);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder sb, int max);
        [DllImport("user32.dll")] public static extern int GetDlgCtrlID(IntPtr hWnd);
        [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr dlg, int id);
        [DllImport("user32.dll")] public static extern IntPtr GetMenu(IntPtr hWnd);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetMenuString(IntPtr menu, uint id, StringBuilder sb, int max, uint flags);
        [DllImport("user32.dll")] public static extern uint GetMenuState(IntPtr menu, uint id, uint flags);
        [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr w, IntPtr l);
        [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr hWnd, uint msg, IntPtr w, IntPtr l);
        [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "SendMessageW")]
        public static extern IntPtr SendMessageText(IntPtr hWnd, uint msg, IntPtr w, StringBuilder l);
        [DllImport("user32.dll")] public static extern bool SendMessageTimeout(IntPtr hWnd, uint msg, IntPtr w, IntPtr l, uint flags, uint timeout, out IntPtr result);
        [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT r);
        [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
        [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int vk);
        [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
        [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdc, uint flags);
        [DllImport("user32.dll")] public static extern int GetSystemMetrics(int i);

        [DllImport("kernel32.dll", SetLastError = true)] public static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);
        [DllImport("kernel32.dll")] public static extern bool CloseHandle(IntPtr h);
        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool ReadProcessMemory(IntPtr proc, IntPtr addr, byte[] buf, IntPtr size, out IntPtr read);
        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool WriteProcessMemory(IntPtr proc, IntPtr addr, byte[] buf, IntPtr size, out IntPtr written);
        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr VirtualAllocEx(IntPtr proc, IntPtr addr, IntPtr size, uint type, uint protect);
        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool VirtualFreeEx(IntPtr proc, IntPtr addr, IntPtr size, uint type);
        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr VirtualQueryEx(IntPtr proc, IntPtr addr, out MEMORY_BASIC_INFORMATION mbi, IntPtr len);
        [DllImport("kernel32.dll")] public static extern bool IsWow64Process(IntPtr proc, out bool wow64);

        [DllImport("dbghelp.dll", SetLastError = true)]
        public static extern bool MiniDumpWriteDump(IntPtr proc, uint pid, Microsoft.Win32.SafeHandles.SafeFileHandle file,
                                                    uint type, IntPtr exc, IntPtr user, IntPtr cb);

        [StructLayout(LayoutKind.Sequential)]
        public struct RECT { public int Left, Top, Right, Bottom; }

        [StructLayout(LayoutKind.Sequential)]
        public struct MEMORY_BASIC_INFORMATION
        {
            public IntPtr BaseAddress, AllocationBase;
            public uint AllocationProtect;
            public IntPtr RegionSize;
            public uint State, Protect, Type;
        }

        public static string Text(IntPtr h)
        {
            IntPtr len;
            if (!SendMessageTimeout(h, WM_GETTEXTLENGTH, IntPtr.Zero, IntPtr.Zero, 2, 500, out len)) return "";
            int n = Math.Min(65536, len.ToInt32() + 1);
            var sb = new StringBuilder(n + 1);
            SendMessageText(h, WM_GETTEXT, (IntPtr)n, sb);
            return sb.ToString();
        }
        public static string ClassOf(IntPtr h) { var sb = new StringBuilder(256); GetClassName(h, sb, 256); return sb.ToString(); }
        public static string TitleOf(IntPtr h) { var sb = new StringBuilder(512); GetWindowText(h, sb, 512); return sb.ToString(); }

        public static List<IntPtr> TopWindows(uint pid)
        {
            var list = new List<IntPtr>();
            EnumWindows(delegate (IntPtr h, IntPtr l) {
                uint p; GetWindowThreadProcessId(h, out p);
                if (p == pid && IsWindowVisible(h)) list.Add(h);
                return true;
            }, IntPtr.Zero);
            return list;
        }
        public static List<IntPtr> Children(IntPtr parent)
        {
            var list = new List<IntPtr>();
            EnumChildWindows(parent, delegate (IntPtr h, IntPtr l) { list.Add(h); return true; }, IntPtr.Zero);
            return list;
        }
    }

    // XInput, for the pad log and the "hold View/Back to mark" shortcut.
    static class XInput
    {
        [StructLayout(LayoutKind.Sequential)]
        public struct STATE { public uint Packet; public ushort Buttons; public byte LT, RT; public short LX, LY, RX, RY; }
        [DllImport("xinput1_4.dll", EntryPoint = "XInputGetState")] static extern int Get14(int user, out STATE s);
        [DllImport("xinput9_1_0.dll", EntryPoint = "XInputGetState")] static extern int Get910(int user, out STATE s);
        static int which = 0;
        public static int GetState(int user, out STATE s)
        {
            if (which == 0) { try { int r = Get14(user, out s); which = 1; return r; } catch (Exception) { which = 2; } }
            if (which == 1) return Get14(user, out s);
            try { return Get910(user, out s); } catch (Exception) { s = new STATE(); which = 3; return -1; }
        }
    }

    // ------------------------------------------------------------------ logging
    public class RunLog
    {
        readonly object gate = new object();
        readonly StreamWriter console, timeline, notes;
        public readonly DateTime Start = DateTime.Now;
        public RunLog(string dir)
        {
            console = Open(Path.Combine(dir, "console.log"));
            timeline = Open(Path.Combine(dir, "timeline.log"));
            notes = Open(Path.Combine(dir, "notes.txt"));
            timeline.WriteLine("# wall_time  frame  ms_since_script_start  source  kind  text");
            timeline.Flush();
        }
        static StreamWriter Open(string p) { return new StreamWriter(new FileStream(p, FileMode.Append, FileAccess.Write, FileShare.ReadWrite), new UTF8Encoding(false)); }
        public static string Now() { return DateTime.Now.ToString("HH:mm:ss.fff"); }
        public void Say(string text, ConsoleColor color)
        {
            lock (gate)
            {
                var old = Console.ForegroundColor;
                Console.ForegroundColor = color;
                Console.WriteLine("[" + DateTime.Now.ToString("HH:mm:ss") + "] " + text);
                Console.ForegroundColor = old;
                console.WriteLine(Now() + " " + text); console.Flush();
            }
        }
        public void Say(string text) { Say(text, ConsoleColor.Gray); }
        public void Event(long frame, long ms, string source, string kind, string text)
        {
            lock (gate) { timeline.WriteLine(Now() + "  " + frame + "  " + ms + "  " + source + "  " + kind + "  " + text); timeline.Flush(); }
        }
        public void Note(string text)
        {
            lock (gate) { notes.WriteLine(Now() + "  " + text); notes.Flush(); }
        }
        public void Close() { lock (gate) { console.Close(); timeline.Close(); notes.Close(); } }
    }

    // ------------------------------------------------------------------ Project64's memory
    public class Pj64Memory : IDisposable
    {
        readonly IntPtr proc;
        public long RdramBase = -1;
        public int RdramSize;
        public Dictionary<uint, uint> Signature;      // N64 address -> word, from the script
        public string Error = "";

        public Pj64Memory(int pid)
        {
            proc = W.OpenProcess(W.PROCESS_QUERY_INFORMATION | W.PROCESS_VM_READ, false, (uint)pid);
            if (proc == IntPtr.Zero) Error = "OpenProcess failed (" + Marshal.GetLastWin32Error() + ")";
        }
        public bool Ok { get { return proc != IntPtr.Zero; } }
        public void Dispose() { if (proc != IntPtr.Zero) W.CloseHandle(proc); }

        public byte[] Read(long addr, int size)
        {
            var buf = new byte[size];
            IntPtr got;
            if (!W.ReadProcessMemory(proc, (IntPtr)addr, buf, (IntPtr)size, out got)) return null;
            if (got.ToInt64() != size) return null;
            return buf;
        }

        class Alloc { public long Base, Total, FirstCommit; public bool SpCommitted; }

        // Project64 reserves 512 MB for the console's physical address space and
        // commits RDRAM at its start and the RSP memories at +0x04000000.
        public bool Locate()
        {
            if (!Ok) return false;
            var allocs = new Dictionary<long, Alloc>();
            long addr = 0x10000;
            int mbiSize = Marshal.SizeOf(typeof(W.MEMORY_BASIC_INFORMATION));
            while (addr < 0x7FFFFFFF0000L)
            {
                W.MEMORY_BASIC_INFORMATION mbi;
                if (W.VirtualQueryEx(proc, (IntPtr)addr, out mbi, (IntPtr)mbiSize) == IntPtr.Zero) break;
                long b = mbi.BaseAddress.ToInt64(), sz = mbi.RegionSize.ToInt64();
                if (sz <= 0) break;
                if (mbi.State != 0x10000 /*MEM_FREE*/)
                {
                    long ab = mbi.AllocationBase.ToInt64();
                    Alloc a;
                    if (!allocs.TryGetValue(ab, out a)) { a = new Alloc(); a.Base = ab; allocs[ab] = a; }
                    a.Total += sz;
                    if (b == ab && mbi.State == W.MEM_COMMIT) a.FirstCommit = sz;
                    if (b == ab + 0x04000000 && mbi.State == W.MEM_COMMIT) a.SpCommitted = true;
                }
                addr = b + sz;
            }
            var cands = allocs.Values.Where(a => a.Total >= 0x20000000 && a.FirstCommit >= 0x400000 && a.SpCommitted).ToList();
            Alloc best = null; int bestScore = -1;
            foreach (var a in cands)
            {
                int score = Score(a.Base);
                if (score > bestScore) { bestScore = score; best = a; }
            }
            if (best == null) { Error = "RDRAM not found (" + cands.Count + " candidates)"; RdramBase = -1; return false; }
            if (Signature != null && Signature.Count > 0 && bestScore < Signature.Count / 2)
            { Error = "RDRAM candidates do not match the script's signature"; RdramBase = -1; return false; }
            RdramBase = best.Base;
            RdramSize = (int)Math.Min(0x800000, best.FirstCommit);
            Error = "";
            return true;
        }

        int Score(long b)
        {
            if (Signature == null) return 0;
            int s = 0;
            foreach (var kv in Signature)
            {
                var w = Read(b + (kv.Key & 0x1FFFFFFF), 4);
                if (w != null && BitConverter.ToUInt32(w, 0) == kv.Value) s++;
            }
            return s;
        }

        // N64 byte order (big-endian), like a real console's RAM.
        public byte[] ReadRdram()
        {
            if (RdramBase < 0 && !Locate()) return null;
            var raw = Read(RdramBase, RdramSize);
            if (raw == null || (Signature != null && Score(RdramBase) < Signature.Count / 2))
            {
                if (!Locate()) return null;            // the emulator was restarted
                raw = Read(RdramBase, RdramSize);
                if (raw == null) return null;
            }
            Swap32(raw);
            return raw;
        }
        public byte[] ReadSpMem()
        {
            if (RdramBase < 0) return null;
            var raw = Read(RdramBase + 0x04000000, 0x2000);
            if (raw != null) Swap32(raw);
            return raw;
        }
        public static void Swap32(byte[] b)
        {
            for (int i = 0; i + 3 < b.Length; i += 4)
            {
                byte t0 = b[i], t1 = b[i + 1];
                b[i] = b[i + 3]; b[i + 1] = b[i + 2]; b[i + 2] = t1; b[i + 3] = t0;
            }
        }
    }

    // ------------------------------------------------------------------ screenshots
    public class Shot { public DateTime When; public byte[] Jpeg; }

    public class ScreenRecorder
    {
        readonly WatcherOptions opt; readonly RunLog log;
        readonly LinkedList<Shot> ring = new LinkedList<Shot>();
        readonly object gate = new object();
        public volatile IntPtr Window = IntPtr.Zero;
        volatile bool stop;
        Thread th;
        DateTime lastTimeline = DateTime.MinValue;
        readonly string timelineDir;
        ImageCodecInfo jpeg; EncoderParameters jpegParams;

        public ScreenRecorder(WatcherOptions o, RunLog l)
        {
            opt = o; log = l;
            timelineDir = Path.Combine(opt.RunDir, "screens");
            Directory.CreateDirectory(timelineDir);
            jpeg = ImageCodecInfo.GetImageEncoders().First(c => c.MimeType == "image/jpeg");
            jpegParams = new EncoderParameters(1);
            jpegParams.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, 72L);
        }
        public void Start() { th = new Thread(Loop); th.IsBackground = true; th.Name = "screens"; th.Start(); }
        public void Stop() { stop = true; }

        public Bitmap Grab(IntPtr h)
        {
            W.RECT r;
            if (h == IntPtr.Zero || !W.GetWindowRect(h, out r) || W.IsIconic(h)) return null;
            int w = r.Right - r.Left, hh = r.Bottom - r.Top;
            if (w < 16 || hh < 16) return null;
            var bmp = new Bitmap(w, hh, PixelFormat.Format24bppRgb);
            using (var g = Graphics.FromImage(bmp)) g.CopyFromScreen(r.Left, r.Top, 0, 0, new Size(w, hh));
            return bmp;
        }
        public static Bitmap GrabScreen()
        {
            int x = W.GetSystemMetrics(76), y = W.GetSystemMetrics(77), w = W.GetSystemMetrics(78), h = W.GetSystemMetrics(79);
            if (w <= 0 || h <= 0) return null;
            var bmp = new Bitmap(w, h, PixelFormat.Format24bppRgb);
            using (var g = Graphics.FromImage(bmp)) g.CopyFromScreen(x, y, 0, 0, new Size(w, h));
            return bmp;
        }
        byte[] Jpeg(Bitmap b, int maxW)
        {
            Bitmap use = b;
            if (b.Width > maxW)
            {
                use = new Bitmap(maxW, (int)((long)b.Height * maxW / b.Width), PixelFormat.Format24bppRgb);
                using (var g = Graphics.FromImage(use)) { g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBilinear; g.DrawImage(b, 0, 0, use.Width, use.Height); }
            }
            using (var ms = new MemoryStream())
            {
                use.Save(ms, jpeg, jpegParams);
                if (use != b) use.Dispose();
                return ms.ToArray();
            }
        }

        void Loop()
        {
            int periodMs = Math.Max(50, 1000 / Math.Max(1, opt.RingFps));
            while (!stop)
            {
                var t = DateTime.Now;
                try
                {
                    using (var b = Grab(Window))
                    {
                        if (b != null)
                        {
                            var shot = new Shot(); shot.When = t; shot.Jpeg = Jpeg(b, 960);
                            lock (gate)
                            {
                                ring.AddLast(shot);
                                while (ring.Count > 0 && (t - ring.First.Value.When).TotalSeconds > opt.RingSeconds) ring.RemoveFirst();
                            }
                            if ((t - lastTimeline).TotalSeconds >= opt.TimelineShotSeconds)
                            {
                                lastTimeline = t;
                                File.WriteAllBytes(Path.Combine(timelineDir, "t_" + t.ToString("HHmmss") + ".jpg"), shot.Jpeg);
                            }
                        }
                    }
                }
                catch (Exception) { }
                int spent = (int)(DateTime.Now - t).TotalMilliseconds;
                Thread.Sleep(Math.Max(10, periodMs - spent));
            }
        }

        public int SaveRing(string dir)
        {
            Directory.CreateDirectory(dir);
            List<Shot> copy;
            lock (gate) copy = ring.ToList();
            foreach (var s in copy) File.WriteAllBytes(Path.Combine(dir, s.When.ToString("HHmmss_fff") + ".jpg"), s.Jpeg);
            return copy.Count;
        }
    }

    // ------------------------------------------------------------------ pad log
    public class PadRecorder
    {
        readonly RunLog log; readonly StreamWriter csv;
        readonly LinkedList<string> ring = new LinkedList<string>();
        readonly object gate = new object();
        volatile bool stop; Thread th;
        public volatile bool MarkRequested;
        DateTime backDown = DateTime.MinValue; bool backFired;

        public PadRecorder(string dir, RunLog l)
        {
            log = l;
            csv = new StreamWriter(new FileStream(Path.Combine(dir, "input.csv"), FileMode.Append, FileAccess.Write, FileShare.ReadWrite));
            csv.WriteLine("time,pad,buttons,lt,rt,lx,ly,rx,ry");
        }
        public void Start() { th = new Thread(Loop); th.IsBackground = true; th.Name = "pad"; th.Start(); }
        public void Stop() { stop = true; }

        void Loop()
        {
            var last = new uint[4]; var present = new bool[4];
            DateTime flush = DateTime.Now;
            while (!stop)
            {
                bool anyBack = false;
                for (int u = 0; u < 4; u++)
                {
                    XInput.STATE s;
                    int r;
                    try { r = XInput.GetState(u, out s); } catch (Exception) { r = -1; s = new XInput.STATE(); }
                    if (r != 0) { if (present[u]) { present[u] = false; Add(RunLog.Now() + "," + (u + 1) + ",disconnected,,,,,,"); } continue; }
                    present[u] = true;
                    if ((s.Buttons & 0x0020) != 0) anyBack = true;   // View / Back
                    if (s.Packet == last[u]) continue;
                    last[u] = s.Packet;
                    Add(RunLog.Now() + "," + (u + 1) + "," + s.Buttons.ToString("X4") + "," + s.LT + "," + s.RT + "," + s.LX + "," + s.LY + "," + s.RX + "," + s.RY);
                }
                if (anyBack)
                {
                    if (backDown == DateTime.MinValue) backDown = DateTime.Now;
                    else if (!backFired && (DateTime.Now - backDown).TotalMilliseconds > 1500) { backFired = true; MarkRequested = true; }
                }
                else { backDown = DateTime.MinValue; backFired = false; }
                if ((DateTime.Now - flush).TotalMilliseconds > 1000) { lock (gate) csv.Flush(); flush = DateTime.Now; }
                Thread.Sleep(8);
            }
            lock (gate) { csv.Flush(); csv.Close(); }
        }
        void Add(string line)
        {
            lock (gate)
            {
                csv.WriteLine(line);
                ring.AddLast(DateTime.Now.Ticks + "|" + line);
                long cut = DateTime.Now.AddSeconds(-60).Ticks;
                while (ring.Count > 0 && long.Parse(ring.First.Value.Split('|')[0]) < cut) ring.RemoveFirst();
            }
        }
        public void SaveRing(string path)
        {
            List<string> copy; lock (gate) copy = ring.ToList();
            File.WriteAllLines(path, new[] { "time,pad,buttons,lt,rt,lx,ly,rx,ry" }.Concat(copy.Select(x => x.Substring(x.IndexOf('|') + 1))));
        }
    }

    // ------------------------------------------------------------------ sound (WASAPI loopback)
    [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDeviceEnumerator
    {
        [PreserveSig] int EnumAudioEndpoints(int dataFlow, int stateMask, out IntPtr devices);
        [PreserveSig] int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint);
    }
    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorCom { }
    [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDevice
    {
        [PreserveSig] int Activate(ref Guid iid, int clsCtx, IntPtr activationParams, [MarshalAs(UnmanagedType.IUnknown)] out object iface);
    }
    [ComImport, Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IAudioClient
    {
        [PreserveSig] int Initialize(int shareMode, int streamFlags, long bufferDuration, long periodicity, IntPtr format, IntPtr sessionGuid);
        [PreserveSig] int GetBufferSize(out uint frames);
        [PreserveSig] int GetStreamLatency(out long latency);
        [PreserveSig] int GetCurrentPadding(out uint frames);
        [PreserveSig] int IsFormatSupported(int shareMode, IntPtr format, out IntPtr closest);
        [PreserveSig] int GetMixFormat(out IntPtr format);
        [PreserveSig] int GetDevicePeriod(out long def, out long min);
        [PreserveSig] int Start();
        [PreserveSig] int Stop();
        [PreserveSig] int Reset();
        [PreserveSig] int SetEventHandle(IntPtr h);
        [PreserveSig] int GetService(ref Guid iid, [MarshalAs(UnmanagedType.IUnknown)] out object service);
    }
    [ComImport, Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IAudioCaptureClient
    {
        [PreserveSig] int GetBuffer(out IntPtr data, out uint frames, out uint flags, out ulong devicePosition, out ulong qpcPosition);
        [PreserveSig] int ReleaseBuffer(uint frames);
        [PreserveSig] int GetNextPacketSize(out uint frames);
    }

    public class SoundRecorder
    {
        readonly RunLog log;
        readonly int keepSeconds;
        readonly LinkedList<KeyValuePair<long, byte[]>> ring = new LinkedList<KeyValuePair<long, byte[]>>();
        readonly object gate = new object();
        volatile bool stop; Thread th;
        public int Channels, Rate, Bits; public bool Float; public int BlockAlign;
        public string Status = "not started";

        public SoundRecorder(RunLog l, int seconds) { log = l; keepSeconds = seconds; }
        public void Start() { th = new Thread(Loop); th.IsBackground = true; th.Name = "sound"; th.SetApartmentState(ApartmentState.MTA); th.Start(); }
        public void Stop() { stop = true; }

        void Loop()
        {
            try
            {
                var en = (IMMDeviceEnumerator)new MMDeviceEnumeratorCom();
                IMMDevice dev;
                Check(en.GetDefaultAudioEndpoint(0 /*render*/, 1 /*multimedia*/, out dev), "default device");
                var iid = typeof(IAudioClient).GUID;
                object o;
                Check(dev.Activate(ref iid, 23 /*CLSCTX_ALL*/, IntPtr.Zero, out o), "activate");
                var client = (IAudioClient)o;
                IntPtr fmt;
                Check(client.GetMixFormat(out fmt), "mix format");
                int tag = Marshal.ReadInt16(fmt, 0);
                Channels = Marshal.ReadInt16(fmt, 2); Rate = Marshal.ReadInt32(fmt, 4);
                BlockAlign = Marshal.ReadInt16(fmt, 12); Bits = Marshal.ReadInt16(fmt, 14);
                Float = tag == 3;
                if (tag == unchecked((short)0xFFFE))
                {
                    var sub = new byte[16];
                    Marshal.Copy(fmt + 24, sub, 0, 16);
                    Float = new Guid(sub) == new Guid("00000003-0000-0010-8000-00aa00389b71");
                }
                Check(client.Initialize(0, 0x00020000 /*LOOPBACK*/, 10000000, 0, fmt, IntPtr.Zero), "initialize");
                var ciid = typeof(IAudioCaptureClient).GUID;
                object co;
                Check(client.GetService(ref ciid, out co), "capture service");
                var cap = (IAudioCaptureClient)co;
                Check(client.Start(), "start");
                Status = "recording the last " + keepSeconds + " s (" + Rate + " Hz, " + Channels + " ch, " + (Float ? "float" : Bits + "-bit") + ")";
                while (!stop)
                {
                    uint packet;
                    while (cap.GetNextPacketSize(out packet) == 0 && packet > 0)
                    {
                        IntPtr data; uint frames, flags; ulong dp, qp;
                        if (cap.GetBuffer(out data, out frames, out flags, out dp, out qp) != 0) break;
                        var bytes = new byte[frames * BlockAlign];
                        if ((flags & 2) == 0) Marshal.Copy(data, bytes, 0, bytes.Length);
                        cap.ReleaseBuffer(frames);
                        long t = DateTime.Now.Ticks;
                        lock (gate)
                        {
                            ring.AddLast(new KeyValuePair<long, byte[]>(t, bytes));
                            long cut = t - (long)keepSeconds * 10000000L;
                            while (ring.Count > 0 && ring.First.Value.Key < cut) ring.RemoveFirst();
                        }
                    }
                    Thread.Sleep(10);
                }
                client.Stop();
            }
            catch (Exception e) { Status = "sound recording unavailable: " + e.Message; }
        }
        static void Check(int hr, string what) { if (hr != 0) throw new Exception(what + " failed 0x" + hr.ToString("X8")); }

        // 16-bit PCM WAV of the ring; silence fills the gaps when nothing played.
        public bool SaveWav(string path)
        {
            List<KeyValuePair<long, byte[]>> copy;
            lock (gate) copy = ring.ToList();
            if (copy.Count == 0 || Rate == 0 || BlockAlign == 0) return false;
            int inBytes = Bits / 8;
            var pcm = new MemoryStream();
            long expected = copy[0].Key;
            foreach (var kv in copy)
            {
                long gapTicks = kv.Key - expected;
                int framesIn = kv.Value.Length / BlockAlign;
                long chunkTicks = (long)framesIn * 10000000L / Rate;
                long startTicks = kv.Key - chunkTicks;
                if (startTicks - expected > 200000) // > 20 ms of nothing
                {
                    long silentFrames = (startTicks - expected) * Rate / 10000000L;
                    if (silentFrames > (long)Rate * 120) silentFrames = (long)Rate * 120;
                    var z = new byte[silentFrames * Channels * 2];
                    pcm.Write(z, 0, z.Length);
                }
                expected = kv.Key;
                var b = kv.Value;
                for (int f = 0; f < framesIn; f++)
                {
                    for (int c = 0; c < Channels; c++)
                    {
                        int off = f * BlockAlign + c * inBytes;
                        short v;
                        if (Float && inBytes == 4) { float x = BitConverter.ToSingle(b, off); if (x > 1f) x = 1f; if (x < -1f) x = -1f; v = (short)(x * 32767f); }
                        else if (inBytes == 2) v = BitConverter.ToInt16(b, off);
                        else if (inBytes == 3) v = (short)((b[off + 2] << 8) | b[off + 1]);
                        else if (inBytes == 4) v = (short)(BitConverter.ToInt32(b, off) >> 16);
                        else v = 0;
                        pcm.WriteByte((byte)(v & 0xFF)); pcm.WriteByte((byte)((v >> 8) & 0xFF));
                    }
                }
            }
            var data = pcm.ToArray();
            using (var f = new BinaryWriter(File.Create(path)))
            {
                f.Write(Encoding.ASCII.GetBytes("RIFF")); f.Write(36 + data.Length); f.Write(Encoding.ASCII.GetBytes("WAVE"));
                f.Write(Encoding.ASCII.GetBytes("fmt ")); f.Write(16); f.Write((short)1); f.Write((short)Channels);
                f.Write(Rate); f.Write(Rate * Channels * 2); f.Write((short)(Channels * 2)); f.Write((short)16);
                f.Write(Encoding.ASCII.GetBytes("data")); f.Write(data.Length); f.Write(data);
            }
            return true;
        }
    }

    // ------------------------------------------------------------------ the watcher
    public class Watcher
    {
        // Project64 3.0.1 menu command ids (Source/Project64/UserInterface/MainMenu.h)
        const int ID_FILE_ENDEMULATION = 4004, ID_RECENT_ROM_START = 4109, ID_SYSTEM_PAUSE = 4153,
                  ID_SYSTEM_SAVE = 4159, ID_CURRENT_SAVE_10 = 4173, ID_CURRENT_SAVE_DEFAULT = 4174,
                  ID_DEBUGGER_SCRIPTS = 4211;
        const int IDC_SCRIPT_LIST = 1297, IDC_RUN_BTN = 1305;

        readonly WatcherOptions opt;
        RunLog log;
        Process pj;
        Pj64Memory memory;
        ScreenRecorder screens; PadRecorder pad; SoundRecorder sound;
        TcpListener listener; Socket client; readonly StringBuilder inbox = new StringBuilder();
        bool helloSeen; string frameHeader = "";
        StreamWriter framesCsv; int framesPart; long framesBytes;
        readonly LinkedList<string> frameTail = new LinkedList<string>();
        long lastFrame = -1, lastFrameMs; DateTime lastFrameAdvance = DateTime.Now; bool stallReported;
        string lastState = "";
        int incidentNo; int fullDumps;
        readonly Dictionary<string, DateTime> seenPopups = new Dictionary<string, DateTime>();
        readonly HashSet<IntPtr> capturedPopups = new HashSet<IntPtr>();
        DateTime nextSnapshot, nextSavestate;
        readonly List<string> incidents = new List<string>();
        readonly Dictionary<string, int> eventCounts = new Dictionary<string, int>();
        string pendingSavestateDir; DateTime pendingSavestateSince; bool pendingSlotRestore;
        readonly StringBuilder typed = new StringBuilder();
        bool keyChordDown;
        string pendingPcsDir;
        volatile bool dumpReplied;
        int frozenIncidents;
        bool ramFoundSaid;

        public Watcher(WatcherOptions o) { opt = o; }

        public static int FreePort()
        {
            var l = new TcpListener(IPAddress.Loopback, 0); l.Start();
            int p = ((IPEndPoint)l.LocalEndpoint).Port; l.Stop(); return p;
        }

        // ---------------------------------------------------------------- main
        public int Run(int pid)
        {
            try { W.SetProcessDPIAware(); } catch (Exception) { }
            Directory.CreateDirectory(opt.RunDir);
            log = new RunLog(opt.RunDir);
            listener = new TcpListener(IPAddress.Loopback, opt.Port);
            listener.Start();
            pj = Process.GetProcessById(pid);
            memory = new Pj64Memory(pid);
            if (!memory.Ok) log.Say("Cannot read Project64's memory: " + memory.Error + " (RAM captures will come from the script instead)", ConsoleColor.Yellow);
            OpenFrames();

            screens = new ScreenRecorder(opt, log); screens.Start();
            pad = new PadRecorder(opt.RunDir, log); pad.Start();
            if (opt.AudioRing) { sound = new SoundRecorder(log, 60); sound.Start(); }

            nextSnapshot = DateTime.Now.AddSeconds(opt.SnapshotSeconds);
            nextSavestate = DateTime.Now.AddSeconds(opt.SavestateSeconds);
            log.Say("Watching Project64 (pid " + pid + "). Run folder: " + opt.RunDir, ConsoleColor.Cyan);
            log.Say("While you play: hold the pad's View/Back button 1.5 s, press Ctrl+Alt+M, or type a note here and press Enter to mark a moment.", ConsoleColor.Cyan);

            if (opt.AutoStart) AutoStart();
            if (sound != null) log.Say("Sound: " + sound.Status);

            DateTime lastPopupScan = DateTime.MinValue;
            while (!pj.HasExited)
            {
                Pump();
                if ((DateTime.Now - lastPopupScan).TotalMilliseconds >= 100) { lastPopupScan = DateTime.Now; ScanPopups(); }
                CheckStall();
                CheckMarks();
                Periodic();
                Thread.Sleep(20);
                try { pj.Refresh(); } catch (Exception) { }
            }
            Finish();
            try { return pj.ExitCode; } catch (Exception) { return -1; }
        }

        IntPtr MainWindow()
        {
            foreach (var h in W.TopWindows((uint)pj.Id))
                if (W.GetMenu(h) != IntPtr.Zero && W.ClassOf(h) != "#32770") return h;
            return IntPtr.Zero;
        }

        bool EmulationRunning(IntPtr main)
        {
            var menu = W.GetMenu(main);
            if (menu == IntPtr.Zero) return lastFrame >= 0;
            uint st = W.GetMenuState(menu, ID_FILE_ENDEMULATION, W.MF_BYCOMMAND);
            if (st == 0xFFFFFFFF) return lastFrame >= 0;
            return (st & (W.MF_GRAYED | W.MF_DISABLED)) == 0;
        }
        bool Paused(IntPtr main)
        {
            var menu = W.GetMenu(main);
            if (menu == IntPtr.Zero) return false;
            var sb = new StringBuilder(64);
            W.GetMenuString(menu, ID_SYSTEM_PAUSE, sb, 64, W.MF_BYCOMMAND);
            return sb.ToString().IndexOf("Resume", StringComparison.OrdinalIgnoreCase) >= 0;
        }

        // ---------------------------------------------------------------- start-up automation
        void AutoStart()
        {
            var t = DateTime.Now; IntPtr main = IntPtr.Zero;
            while ((main = MainWindow()) == IntPtr.Zero && !pj.HasExited && (DateTime.Now - t).TotalSeconds < 60) { Thread.Sleep(200); pj.Refresh(); }
            if (main == IntPtr.Zero) { log.Say("Project64's window did not appear.", ConsoleColor.Yellow); return; }
            screens.Window = main;

            bool told = false;
            while (!pj.HasExited)
            {
                var other = W.TopWindows((uint)pj.Id).Where(h => h != main && W.ClassOf(h) == "#32770").ToList();
                if (other.Count == 0) break;
                if (!told) { told = true; log.Say("Close Project64's \"" + W.TitleOf(other[0]) + "\" window to continue.", ConsoleColor.Yellow); }
                Pump(); Thread.Sleep(200);
            }
            Thread.Sleep(500);

            if (!helloSeen)
            {
                W.PostMessage(main, W.WM_COMMAND, (IntPtr)ID_DEBUGGER_SCRIPTS, IntPtr.Zero);
                IntPtr dlg = WaitWindow("Scripts", 8);
                bool started = false;
                if (dlg != IntPtr.Zero) started = RunScriptFromList(dlg);
                if (!started)
                    log.Say("Could not start the script by itself. In Project64: Debugger > Scripts..., double-click " + opt.ScriptName + ".", ConsoleColor.Yellow);
                t = DateTime.Now;
                while (!helloSeen && !pj.HasExited && (DateTime.Now - t).TotalSeconds < (started ? 10 : 600)) { Pump(); Thread.Sleep(50); }
                if (!helloSeen) { log.Say("The capture script did not connect; the watcher keeps recording everything else.", ConsoleColor.Yellow); }
            }

            if (!string.IsNullOrEmpty(opt.RomPath) && !EmulationRunning(main))
            {
                log.Say("Opening the ROM: " + Path.GetFileName(opt.RomPath), ConsoleColor.Cyan);
                W.PostMessage(main, W.WM_COMMAND, (IntPtr)ID_RECENT_ROM_START, IntPtr.Zero);
                t = DateTime.Now;
                while (lastFrame < 1 && !pj.HasExited && (DateTime.Now - t).TotalSeconds < 20) { Pump(); ScanPopups(); Thread.Sleep(50); }
                if (lastFrame < 1 && helloSeen) log.Say("The ROM did not start; open it in Project64 (File > Open ROM). Capture is running.", ConsoleColor.Yellow);
            }
            W.SetForegroundWindow(main);
        }

        IntPtr WaitWindow(string title, int seconds)
        {
            var t = DateTime.Now;
            while ((DateTime.Now - t).TotalSeconds < seconds && !pj.HasExited)
            {
                foreach (var h in W.TopWindows((uint)pj.Id))
                    if (W.TitleOf(h).StartsWith(title, StringComparison.OrdinalIgnoreCase)) return h;
                Pump(); Thread.Sleep(100);
            }
            return IntPtr.Zero;
        }

        // Select our script in the Scripts window's list (a 32-bit list view in
        // another process) and press Run.
        bool RunScriptFromList(IntPtr dlg)
        {
            IntPtr list = W.GetDlgItem(dlg, IDC_SCRIPT_LIST);
            if (list == IntPtr.Zero) return false;
            IntPtr proc = W.OpenProcess(W.PROCESS_VM_OPERATION | W.PROCESS_VM_READ | W.PROCESS_VM_WRITE | W.PROCESS_QUERY_INFORMATION, false, (uint)pj.Id);
            if (proc == IntPtr.Zero) return false;
            IntPtr remote = IntPtr.Zero;
            try
            {
                bool wow; W.IsWow64Process(proc, out wow);
                bool target32 = wow || IntPtr.Size == 4;
                remote = W.VirtualAllocEx(proc, IntPtr.Zero, (IntPtr)4096, W.MEM_COMMIT | W.MEM_RESERVE, W.PAGE_READWRITE);
                if (remote == IntPtr.Zero) return false;
                long textAddr = remote.ToInt64() + 512;
                int count = W.SendMessage(list, W.LVM_GETITEMCOUNT, IntPtr.Zero, IntPtr.Zero).ToInt32();
                for (int i = 0; i < count; i++)
                {
                    var item = LvItem(target32, 0, 1, 0, 0, textAddr, 260);
                    IntPtr wr;
                    W.WriteProcessMemory(proc, remote, item, (IntPtr)item.Length, out wr);
                    W.SendMessage(list, W.LVM_GETITEMTEXTW, (IntPtr)i, remote);
                    var buf = new byte[520]; IntPtr rd;
                    W.ReadProcessMemory(proc, (IntPtr)textAddr, buf, (IntPtr)520, out rd);
                    string name = Encoding.Unicode.GetString(buf); int z = name.IndexOf('\0'); if (z >= 0) name = name.Substring(0, z);
                    if (!string.Equals(name, opt.ScriptName, StringComparison.OrdinalIgnoreCase)) continue;
                    var sel = LvItem(target32, 0x8 /*LVIF_STATE*/, 0, 0x3, 0x3, 0, 0);   // selected | focused
                    W.WriteProcessMemory(proc, remote, sel, (IntPtr)sel.Length, out wr);
                    W.SendMessage(list, W.LVM_SETITEMSTATE, (IntPtr)i, remote);
                    Thread.Sleep(150);
                    IntPtr btn = W.GetDlgItem(dlg, IDC_RUN_BTN);
                    W.SendMessage(dlg, W.WM_COMMAND, (IntPtr)IDC_RUN_BTN, btn);    // BN_CLICKED
                    log.Say("Started " + opt.ScriptName + " in Project64's Scripts window.");
                    return true;
                }
                log.Say(opt.ScriptName + " is not in Project64's Scripts list.", ConsoleColor.Yellow);
                return false;
            }
            finally
            {
                if (remote != IntPtr.Zero) W.VirtualFreeEx(proc, remote, IntPtr.Zero, W.MEM_RELEASE);
                W.CloseHandle(proc);
            }
        }

        // LVITEMW laid out for a 32-bit or 64-bit target process.
        static byte[] LvItem(bool target32, uint mask, int subItem, uint state, uint stateMask, long text, int cch)
        {
            var ms = new MemoryStream(); var w = new BinaryWriter(ms);
            w.Write(mask); w.Write(0); w.Write(subItem); w.Write(state); w.Write(stateMask);
            if (target32) { w.Write((uint)text); w.Write(cch); w.Write(0); w.Write(0); }
            else { w.Write(0); w.Write((ulong)text); w.Write(cch); w.Write(0); w.Write(0UL); }
            w.Write(new byte[64]);
            return ms.ToArray();
        }

        // ---------------------------------------------------------------- socket
        void Pump()
        {
            try
            {
                if (client == null && listener.Pending())
                {
                    client = listener.AcceptSocket();
                    client.NoDelay = true;
                    log.Say("Capture script connected.");
                }
                if (client == null) return;
                int avail = client.Available;
                if (avail > 0)
                {
                    var buf = new byte[Math.Min(avail, 1 << 20)];
                    int n = client.Receive(buf);
                    inbox.Append(Encoding.ASCII.GetString(buf, 0, n));
                }
                else if (client.Poll(0, SelectMode.SelectRead) && client.Available == 0)
                {
                    log.Say("Capture script disconnected.", ConsoleColor.Yellow);
                    client.Close(); client = null; return;
                }
                string all = inbox.ToString();
                int start = 0, nl;
                while ((nl = all.IndexOf('\n', start)) >= 0)
                {
                    Handle(all.Substring(start, nl - start).TrimEnd('\r'));
                    start = nl + 1;
                }
                inbox.Remove(0, start);
            }
            catch (Exception e) { log.Say("socket: " + e.Message, ConsoleColor.Yellow); try { client.Close(); } catch (Exception) { } client = null; }
        }

        void Send(string line)
        {
            if (client == null) return;
            try { client.Send(Encoding.ASCII.GetBytes(line + "\n")); } catch (Exception) { }
        }

        void Handle(string line)
        {
            if (line.StartsWith("F "))
            {
                string row = line.Substring(2);
                WriteFrame(row);
                frameTail.AddLast(row); if (frameTail.Count > 3600) frameTail.RemoveFirst();
                int c1 = row.IndexOf(','), c2 = c1 < 0 ? -1 : row.IndexOf(',', c1 + 1);
                long f; if (c1 > 0 && long.TryParse(row.Substring(0, c1), out f))
                {
                    if (f != lastFrame) { lastFrame = f; lastFrameAdvance = DateTime.Now; if (stallReported) { stallReported = false; log.Say("Frames are moving again (frame " + f + ")."); } }
                    long ms; if (c2 > 0 && long.TryParse(row.Substring(c1 + 1, c2 - c1 - 1), out ms)) lastFrameMs = ms;
                }
                lastState = row;
                return;
            }
            if (line.StartsWith("E "))
            {
                var p = line.Split(new[] { ' ' }, 5);
                if (p.Length < 4) return;
                string kind = p[3], text = p.Length > 4 ? p[4] : "";
                long fr = 0, ms = 0; long.TryParse(p[1], out fr); long.TryParse(p[2], out ms);
                log.Event(fr, ms, "game", kind, text);
                int c; eventCounts.TryGetValue(kind, out c); eventCounts[kind] = c + 1;
                switch (kind)
                {
                    case "engine": case "switch": case "cb_error": case "unmapped_read": case "script_error": case "picture_moving":
                        log.Say(kind + ": " + text, kind == "unmapped_read" || kind == "cb_error" || kind == "script_error" ? ConsoleColor.Yellow : ConsoleColor.Gray); break;
                    case "picture_frozen":
                        log.Say("The picture has not changed for 5 s: " + text, ConsoleColor.Yellow);
                        if (++frozenIncidents <= 3) Incident("frozen", text, true); break;
                    case "mark":
                        Incident("mark", text, true); break;
                }
                return;
            }
            if (line.StartsWith("HELLO "))
            {
                var p = line.Split(new[] { ' ' }, 4);
                if (p.Length >= 3 && opt.Token != null && p[2] != opt.Token) { log.Say("A capture script from another run tried to connect; ignored."); try { client.Close(); } catch (Exception) { } client = null; return; }
                helloSeen = true;
                if (p.Length == 4 && frameHeader != p[3]) { frameHeader = p[3]; WriteFrame(null); }
                Send("WELCOME");
                return;
            }
            if (line.StartsWith("SIG "))
            {
                var sig = new Dictionary<uint, uint>();
                foreach (var kv in line.Substring(4).Split(' '))
                {
                    var ab = kv.Split(':');
                    if (ab.Length != 2) continue;
                    uint a, v;
                    if (uint.TryParse(ab[0], System.Globalization.NumberStyles.HexNumber, null, out a) &&
                        uint.TryParse(ab[1], System.Globalization.NumberStyles.HexNumber, null, out v) && v != 0xDEADBEEF) sig[a] = v;
                }
                if (sig.Count >= 4) memory.Signature = sig;
                if (memory.Ok && memory.Locate())
                { if (!ramFoundSaid) { ramFoundSaid = true; log.Say("Found the console's RAM inside Project64 (" + (memory.RdramSize >> 20) + " MB)."); } }
                else if (lastFrame > 0) log.Say("Console RAM not found in Project64's memory: " + memory.Error + " (the script will dump RAM itself)", ConsoleColor.Yellow);
                return;
            }
            if (line.StartsWith("DUMPED "))
            {
                dumpReplied = true;
                if (!line.StartsWith("DUMPED 1")) log.Say("The script could not write its part of the capture: " + line.Substring(9), ConsoleColor.Yellow);
                return;
            }
            if (line.StartsWith("PCS "))
            {
                if (pendingPcsDir != null) { try { File.WriteAllText(Path.Combine(pendingPcsDir, "pc_samples.txt"), line.Substring(4).Replace(' ', '\n') + "\n"); } catch (Exception) { } pendingPcsDir = null; }
                return;
            }
            if (line.StartsWith("PONG ")) return;
        }

        void OpenFrames()
        {
            framesCsv = new StreamWriter(new FileStream(Path.Combine(opt.RunDir, "frames-" + framesPart.ToString("000") + ".csv"),
                                         FileMode.Append, FileAccess.Write, FileShare.ReadWrite), new UTF8Encoding(false), 1 << 16);
            framesBytes = 0;
            if (frameHeader.Length > 0) framesCsv.WriteLine(frameHeader);
        }
        DateTime lastFramesFlush = DateTime.Now;
        void WriteFrame(string row)
        {
            if (row == null) { framesCsv.WriteLine(frameHeader); return; }
            framesCsv.WriteLine(row);
            framesBytes += row.Length + 1;
            if ((DateTime.Now - lastFramesFlush).TotalMilliseconds > 500) { framesCsv.Flush(); lastFramesFlush = DateTime.Now; }
            if (framesBytes > 48L * 1024 * 1024) { framesCsv.Close(); framesPart++; OpenFrames(); }
        }

        // ---------------------------------------------------------------- detection
        void ScanPopups()
        {
            IntPtr main = MainWindow();
            if (main != IntPtr.Zero) screens.Window = main;
            foreach (var h in W.TopWindows((uint)pj.Id))
            {
                if (h == main || W.ClassOf(h) != "#32770") continue;
                if (!IsMessageBox(h)) continue;
                if (capturedPopups.Contains(h)) continue;
                capturedPopups.Add(h);
                string caption = W.TitleOf(h);
                IntPtr txt = W.GetDlgItem(h, 0xFFFF);
                string text = txt != IntPtr.Zero ? W.Text(txt) : "";
                string key = caption + "|" + text;
                DateTime seen;
                if (seenPopups.TryGetValue(key, out seen) && (DateTime.Now - seen).TotalSeconds < 10) continue;
                seenPopups[key] = DateTime.Now;
                log.Say("PROJECT64 ERROR BOX: " + caption + ": " + text.Replace("\r", " ").Replace("\n", " | "), ConsoleColor.Red);
                log.Say("Capturing now. Please do NOT click OK until this says it is done.", ConsoleColor.Red);
                string dir = Incident("popup", caption + ": " + text.Replace("\r", "").Replace("\n", " | "), false, h);
                log.Say("Done capturing (" + dir + "). You can click OK in Project64 now.", ConsoleColor.Green);
            }
        }

        static bool IsMessageBox(IntPtr h)
        {
            bool hasText = false, hasButton = false;
            foreach (var c in W.Children(h))
            {
                int id = W.GetDlgCtrlID(c) & 0xFFFF;
                string cls = W.ClassOf(c);
                if (id == 0xFFFF && cls == "Static") hasText = true;
                else if (cls == "Button" && id >= 1 && id <= 11) hasButton = true;
                else if (id == 0x14 && cls == "Static") { }
                else return false;
            }
            return hasText && hasButton;
        }

        void CheckStall()
        {
            if (!helloSeen || lastFrame < 1 || stallReported) return;
            if ((DateTime.Now - lastFrameAdvance).TotalSeconds < opt.StallSeconds) return;
            IntPtr main = MainWindow();
            if (main == IntPtr.Zero || W.IsIconic(main) || Paused(main) || !EmulationRunning(main)) { lastFrameAdvance = DateTime.Now; return; }
            if (W.TopWindows((uint)pj.Id).Any(h => h != main && W.ClassOf(h) == "#32770" && IsMessageBox(h))) return;
            stallReported = true;
            log.Say("No new frame for " + opt.StallSeconds + " s (last frame " + lastFrame + "): Project64 looks stuck. Capturing.", ConsoleColor.Red);
            Incident("stall", "no frame for " + opt.StallSeconds + " s after frame " + lastFrame, false);
        }

        void CheckMarks()
        {
            bool chord = (W.GetAsyncKeyState(0x11) & 0x8000) != 0 && (W.GetAsyncKeyState(0x12) & 0x8000) != 0 && (W.GetAsyncKeyState(0x4D) & 0x8000) != 0;
            if (chord && !keyChordDown) { keyChordDown = true; log.Say("Marked (Ctrl+Alt+M)."); Send("MARK Ctrl+Alt+M"); if (client == null || !helloSeen) Incident("mark", "Ctrl+Alt+M", true); }
            if (!chord) keyChordDown = false;
            if (pad.MarkRequested)
            {
                pad.MarkRequested = false;
                log.Say("Marked (View/Back held).");
                Send("MARK pad View/Back held");
                if (client == null || !helloSeen) Incident("mark", "pad View/Back held", true);
            }
            try
            {
                while (Console.KeyAvailable)
                {
                    var k = Console.ReadKey(true);
                    if (k.Key == ConsoleKey.Enter)
                    {
                        string note = typed.ToString().Trim(); typed.Clear(); Console.WriteLine();
                        if (note.Length == 0) continue;
                        log.Note(note);
                        log.Event(lastFrame, lastFrameMs, "you", "note", note);
                        log.Say("Note saved: " + note, ConsoleColor.Green);
                        Send("MARK note: " + note);
                        if (client == null || !helloSeen) Incident("mark", "note: " + note, true);
                    }
                    else if (k.Key == ConsoleKey.Backspace) { if (typed.Length > 0) { typed.Length--; Console.Write("\b \b"); } }
                    else if (k.KeyChar >= ' ') { typed.Append(k.KeyChar); Console.Write(k.KeyChar); }
                }
            }
            catch (InvalidOperationException) { }
        }

        void Periodic()
        {
            var now = DateTime.Now;
            IntPtr main = MainWindow();
            bool running = main != IntPtr.Zero && helloSeen && lastFrame > 0 && (now - lastFrameAdvance).TotalSeconds < 2;
            if (now >= nextSnapshot)
            {
                nextSnapshot = now.AddSeconds(opt.SnapshotSeconds);
                if (running) Snapshot();
            }
            if (opt.SavestateSeconds > 0 && now >= nextSavestate && pendingSavestateDir == null)
            {
                nextSavestate = now.AddSeconds(opt.SavestateSeconds);
                if (running && !Paused(main)) RequestSavestate(Path.Combine(opt.RunDir, "snapshots"), "periodic");
            }
            PollSavestate();
        }

        void Snapshot()
        {
            try
            {
                var ram = memory.Ok ? memory.ReadRdram() : null;
                if (ram == null) return;
                string dir = Path.Combine(opt.RunDir, "snapshots"); Directory.CreateDirectory(dir);
                string name = "rdram_f" + lastFrame + "_" + DateTime.Now.ToString("HHmmss") + ".bin.gz";
                using (var f = File.Create(Path.Combine(dir, name)))
                using (var gz = new GZipStream(f, CompressionLevel.Fastest)) gz.Write(ram, 0, ram.Length);
                Prune(dir, "rdram_*.bin.gz", 8);
            }
            catch (Exception e) { log.Say("snapshot: " + e.Message, ConsoleColor.Yellow); }
        }

        static void Prune(string dir, string pattern, int keep)
        {
            var files = new DirectoryInfo(dir).GetFiles(pattern).OrderByDescending(f => f.LastWriteTimeUtc).ToList();
            for (int i = keep; i < files.Count; i++) { try { files[i].Delete(); } catch (Exception) { } }
        }

        // ---------------------------------------------------------------- savestates
        DateTime savestateRequested;
        void RequestSavestate(string destDir, string why)
        {
            IntPtr main = MainWindow();
            if (main == IntPtr.Zero) return;
            Directory.CreateDirectory(destDir);
            pendingSavestateDir = destDir; pendingSavestateSince = DateTime.Now; savestateRequested = DateTime.Now;
            log.Event(lastFrame, lastFrameMs, "watcher", "savestate", why);
            W.PostMessage(main, W.WM_COMMAND, (IntPtr)ID_CURRENT_SAVE_10, IntPtr.Zero);
            W.PostMessage(main, W.WM_COMMAND, (IntPtr)ID_SYSTEM_SAVE, IntPtr.Zero);
            pendingSlotRestore = true;
        }
        void PollSavestate()
        {
            if (pendingSavestateDir == null) return;
            bool timeout = (DateTime.Now - pendingSavestateSince).TotalSeconds > 6;
            FileInfo found = null;
            foreach (var d in opt.SaveDirs)
            {
                try
                {
                    if (!Directory.Exists(d)) continue;
                    foreach (var f in new DirectoryInfo(d).GetFiles("*.pj*", SearchOption.AllDirectories))
                        if (f.LastWriteTime >= savestateRequested.AddSeconds(-1) && (found == null || f.LastWriteTime > found.LastWriteTime)) found = f;
                }
                catch (Exception) { }
            }
            if (found != null && (DateTime.Now - found.LastWriteTime).TotalMilliseconds > 400)
            {
                try
                {
                    string dest = Path.Combine(pendingSavestateDir, "state_f" + lastFrame + "_" + DateTime.Now.ToString("HHmmss") + "_" + found.Name);
                    File.Copy(found.FullName, dest, true);
                    if (pendingSavestateDir.EndsWith("snapshots")) Prune(pendingSavestateDir, "state_*", 5);
                }
                catch (Exception e) { log.Say("savestate copy: " + e.Message, ConsoleColor.Yellow); }
                timeout = true;
            }
            if (timeout)
            {
                if (found == null) log.Say("Project64 did not write a savestate (it may have been busy).", ConsoleColor.DarkGray);
                pendingSavestateDir = null;
                if (pendingSlotRestore) { IntPtr main = MainWindow(); if (main != IntPtr.Zero) W.PostMessage(main, W.WM_COMMAND, (IntPtr)ID_CURRENT_SAVE_DEFAULT, IntPtr.Zero); pendingSlotRestore = false; }
            }
        }

        // ---------------------------------------------------------------- incidents
        string Incident(string kind, string text, bool cpuRunning) { return Incident(kind, text, cpuRunning, IntPtr.Zero); }

        bool inIncident;
        string Incident(string kind, string text, bool cpuRunning, IntPtr popup)
        {
            if (inIncident)
            {   // a mark or frozen picture reported while another capture is being written
                log.Event(lastFrame, lastFrameMs, "watcher", "incident_skipped", kind + " " + text);
                return "";
            }
            inIncident = true;
            try { return IncidentInner(kind, text, cpuRunning, popup); }
            finally { inIncident = false; }
        }

        string IncidentInner(string kind, string text, bool cpuRunning, IntPtr popup)
        {
            incidentNo++;
            string dir = Path.Combine(opt.RunDir, "incidents", incidentNo.ToString("00") + "_" + kind + "_" + DateTime.Now.ToString("HHmmss"));
            Directory.CreateDirectory(dir);
            var sum = new StringBuilder();
            sum.AppendLine("kind: " + kind);
            sum.AppendLine("time: " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff"));
            sum.AppendLine("text: " + text);
            sum.AppendLine("last frame: " + lastFrame + " (" + (DateTime.Now - lastFrameAdvance).TotalSeconds.ToString("0.0") + " s ago)");
            sum.AppendLine("last state: " + frameHeader);
            sum.AppendLine("            " + lastState);
            log.Event(lastFrame, lastFrameMs, "watcher", "incident", kind + " " + Path.GetFileName(dir) + " " + text);
            incidents.Add(Path.GetFileName(dir) + "  " + text);

            // 1. the console's RAM straight from Project64 (milliseconds)
            try
            {
                var ram = memory.Ok ? memory.ReadRdram() : null;
                if (ram != null) { File.WriteAllBytes(Path.Combine(dir, "rdram.bin"), ram); sum.AppendLine("rdram.bin: from Project64's memory"); }
                else sum.AppendLine("rdram.bin: not available from Project64's memory (" + memory.Error + ")");
                var sp = memory.Ok ? memory.ReadSpMem() : null;
                if (sp != null) File.WriteAllBytes(Path.Combine(dir, "spmem.bin"), sp);
            }
            catch (Exception e) { sum.AppendLine("rdram: " + e.Message); }

            // 2. registers, the script's frame ring, resident code (the script)
            bool ramFromScript = !memory.Ok || memory.RdramBase < 0;
            dumpReplied = false;
            if (client != null && helloSeen)
            {
                pendingPcsDir = dir;
                Send("DUMP " + (ramFromScript ? "1" : "0") + " " + dir.Replace('\\', '/') + "/script");
                Send("PCS 48");
            }

            // 3. pictures
            try
            {
                using (var b = ScreenRecorder.GrabScreen()) if (b != null) b.Save(Path.Combine(dir, "screen.png"), ImageFormat.Png);
                if (popup != IntPtr.Zero) using (var b = screens.Grab(popup)) if (b != null) b.Save(Path.Combine(dir, "error_box.png"), ImageFormat.Png);
                int n = screens.SaveRing(Path.Combine(dir, "last_" + opt.RingSeconds + "s"));
                sum.AppendLine("screens: " + n + " pictures from the last " + opt.RingSeconds + " s");
            }
            catch (Exception e) { sum.AppendLine("screens: " + e.Message); }

            // 4. sound and pad
            try { if (sound != null && sound.SaveWav(Path.Combine(dir, "sound_last60s.wav"))) sum.AppendLine("sound: sound_last60s.wav"); else sum.AppendLine("sound: " + (sound == null ? "off" : sound.Status)); }
            catch (Exception e) { sum.AppendLine("sound: " + e.Message); }
            try { pad.SaveRing(Path.Combine(dir, "pad_last60s.csv")); } catch (Exception) { }
            try { File.WriteAllLines(Path.Combine(dir, "frames_tail.csv"), new[] { frameHeader }.Concat(frameTail)); } catch (Exception) { }

            // 5. Project64 itself: thread stacks always, whole memory for error boxes
            if (kind == "popup" || kind == "stall")
            {
                WriteMinidump(Path.Combine(dir, "project64_small.dmp"), false, sum);
                if (opt.FullDumps && fullDumps < 2 && FreeGb(dir) > 8)
                {
                    fullDumps++;
                    WriteMinidump(Path.Combine(dir, "project64_full.dmp"), true, sum);
                }
            }

            // 6. a savestate while the CPU still runs
            if (cpuRunning && pendingSavestateDir == null) RequestSavestate(dir, kind);

            // let the script's DUMP and PCS replies arrive (the error box keeps the emulator waiting)
            var t = DateTime.Now;
            while ((DateTime.Now - t).TotalMilliseconds < (ramFromScript ? 30000 : 5000) && client != null && helloSeen)
            {
                Pump();
                if (dumpReplied && pendingPcsDir == null) break;
                Thread.Sleep(20);
            }
            File.WriteAllText(Path.Combine(dir, "incident.txt"), sum.ToString());
            log.Say("Incident " + incidentNo + " (" + kind + ") saved: " + dir, kind == "mark" ? ConsoleColor.Green : ConsoleColor.Yellow);
            return dir;
        }

        void WriteMinidump(string path, bool full, StringBuilder sum)
        {
            IntPtr h = W.OpenProcess(W.PROCESS_QUERY_INFORMATION | W.PROCESS_VM_READ | W.PROCESS_DUP_HANDLE, false, (uint)pj.Id);
            if (h == IntPtr.Zero) { sum.AppendLine(Path.GetFileName(path) + ": cannot open Project64"); return; }
            try
            {
                // DataSegs|HandleData|UnloadedModules|IndirectlyReferencedMemory|ProcessThreadData|FullMemoryInfo|ThreadInfo (+FullMemory)
                uint type = 0x1 | 0x4 | 0x20 | 0x40 | 0x100 | 0x800 | 0x1000 | (full ? 0x2u : 0u);
                var sw = Stopwatch.StartNew();
                using (var fs = new FileStream(path, FileMode.Create, FileAccess.ReadWrite, FileShare.None))
                {
                    bool ok = W.MiniDumpWriteDump(h, (uint)pj.Id, fs.SafeFileHandle, type, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);
                    sum.AppendLine(Path.GetFileName(path) + ": " + (ok ? (fs.Length >> 20) + " MB in " + sw.ElapsedMilliseconds + " ms" : "failed " + Marshal.GetLastWin32Error()));
                }
            }
            catch (Exception e) { sum.AppendLine(Path.GetFileName(path) + ": " + e.Message); }
            finally { W.CloseHandle(h); }
        }

        static double FreeGb(string path)
        {
            try { return new DriveInfo(Path.GetPathRoot(Path.GetFullPath(path))).AvailableFreeSpace / 1073741824.0; } catch (Exception) { return 0; }
        }

        // ---------------------------------------------------------------- end
        void Finish()
        {
            int code = 0; try { code = pj.ExitCode; } catch (Exception) { }
            log.Say("Project64 closed (exit code " + code + ").", ConsoleColor.Cyan);
            screens.Stop(); pad.Stop(); if (sound != null) sound.Stop();
            try { framesCsv.Flush(); framesCsv.Close(); } catch (Exception) { }
            try { if (client != null) client.Close(); listener.Stop(); } catch (Exception) { }
            if (code != 0 && incidents.Count == 0) incidents.Add("Project64 exited with code " + code + " and no error box was seen (a crash?)");
            WriteWindowsEvents();
            var md = new StringBuilder();
            md.AppendLine("# Playtest run " + Path.GetFileName(opt.RunDir));
            md.AppendLine();
            md.AppendLine("- Started " + log.Start.ToString("yyyy-MM-dd HH:mm:ss") + ", ended " + DateTime.Now.ToString("HH:mm:ss") + " (" + (DateTime.Now - log.Start).TotalMinutes.ToString("0.0") + " min)");
            md.AppendLine("- ROM: " + opt.RomPath);
            md.AppendLine("- Frames recorded: " + Math.Max(0, lastFrame) + "; Project64 exit code " + code);
            md.AppendLine("- Sound ring: " + (sound == null ? "off" : sound.Status));
            md.AppendLine();
            md.AppendLine("## Incidents (" + incidents.Count + ")");
            foreach (var i in incidents) md.AppendLine("- " + i);
            md.AppendLine();
            md.AppendLine("## Game events");
            foreach (var kv in eventCounts.OrderBy(k => k.Key)) md.AppendLine("- " + kv.Key + ": " + kv.Value);
            File.WriteAllText(Path.Combine(opt.RunDir, "summary.md"), md.ToString());
            memory.Dispose();
            log.Say("Summary written: " + Path.Combine(opt.RunDir, "summary.md"), ConsoleColor.Cyan);
            log.Close();
        }

        void WriteWindowsEvents()
        {
            try
            {
                var sb = new StringBuilder();
                using (var ev = new EventLog("Application"))
                {
                    var since = log.Start.AddMinutes(-1);
                    for (int i = ev.Entries.Count - 1; i >= 0 && i >= ev.Entries.Count - 3000; i--)
                    {
                        var e = ev.Entries[i];
                        if (e.TimeGenerated < since) break;
                        string m = e.Message ?? "";
                        if (m.IndexOf("Project64", StringComparison.OrdinalIgnoreCase) < 0 && e.Source.IndexOf("Project64", StringComparison.OrdinalIgnoreCase) < 0) continue;
                        sb.AppendLine(e.TimeGenerated.ToString("HH:mm:ss") + " " + e.Source + " " + e.EntryType + " " + e.InstanceId);
                        sb.AppendLine(m); sb.AppendLine();
                    }
                }
                Directory.CreateDirectory(Path.Combine(opt.RunDir, "pj64"));
                File.WriteAllText(Path.Combine(opt.RunDir, "pj64", "windows_events.txt"), sb.Length > 0 ? sb.ToString() : "No Windows Application-log entries about Project64 during this run.\n");
            }
            catch (Exception e) { log.Say("Windows event log: " + e.Message, ConsoleColor.DarkGray); }
        }
    }
}
