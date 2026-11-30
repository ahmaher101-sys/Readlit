// Readlit portable launcher.
// The whole app is embedded as a zip resource. First run (or a new version):
// unpack once into %LOCALAPPDATA%\Readlit\runtime\<version>\ with a small
// progress window. Every later run: start the unpacked app immediately.
// Old versions are removed automatically, so only one copy ever exists.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Readlit")]
[assembly: AssemblyProduct("Readlit")]
[assembly: AssemblyDescription("Subtitles for everything")]
[assembly: AssemblyVersion("0.2.0.0")]
[assembly: AssemblyFileVersion("0.2.0.0")]

static class Launcher
{
    const string Version = "@@VERSION@@";

    [STAThread]
    static int Main(string[] args)
    {
        string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Readlit");
        string runtimeRoot = Path.Combine(root, "runtime");
        string target = Path.Combine(runtimeRoot, Version);
        string appExe = Path.Combine(target, "Readlit.exe");
        bool quiet = Environment.GetEnvironmentVariable("READLIT_QUIET") == "1";

        if (!File.Exists(Path.Combine(target, ".ready")) || !File.Exists(appExe))
        {
            string error = Unpack(runtimeRoot, target, quiet);
            if (error != null)
            {
                MessageBox.Show("Readlit couldn't unpack itself:\n\n" + error, "Readlit", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }
        RemoveOldVersions(runtimeRoot, target);

        ProcessStartInfo psi = new ProcessStartInfo(appExe, JoinArgs(args));
        psi.UseShellExecute = false;
        psi.WorkingDirectory = target;
        psi.EnvironmentVariables["READLIT_EXE"] = Assembly.GetExecutingAssembly().Location;
        Process p = Process.Start(psi);
        if (Array.IndexOf(args, "--selftest") >= 0)
        {
            p.WaitForExit();
            return p.ExitCode;
        }
        return 0;
    }

    static string Unpack(string runtimeRoot, string target, bool quiet)
    {
        string partial = target + ".partial";
        string error = null;
        Splash splash = quiet ? null : new Splash();
        Thread worker = new Thread(delegate ()
        {
            try
            {
                if (Directory.Exists(partial)) Directory.Delete(partial, true);
                Directory.CreateDirectory(partial);
                using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
                using (ZipArchive zip = new ZipArchive(s, ZipArchiveMode.Read))
                {
                    long total = 0, done = 0;
                    foreach (ZipArchiveEntry e in zip.Entries) total += e.Length;
                    byte[] buffer = new byte[1 << 20];
                    foreach (ZipArchiveEntry e in zip.Entries)
                    {
                        string path = Path.GetFullPath(Path.Combine(partial, e.FullName));
                        if (!path.StartsWith(partial, StringComparison.OrdinalIgnoreCase)) continue;
                        if (e.FullName.EndsWith("/")) { Directory.CreateDirectory(path); continue; }
                        Directory.CreateDirectory(Path.GetDirectoryName(path));
                        using (Stream src = e.Open())
                        using (FileStream dst = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 16))
                        {
                            int n;
                            while ((n = src.Read(buffer, 0, buffer.Length)) > 0)
                            {
                                dst.Write(buffer, 0, n);
                                done += n;
                                if (splash != null) splash.SetProgress(total > 0 ? (double)done / total : 0);
                            }
                        }
                    }
                }
                File.WriteAllText(Path.Combine(partial, ".ready"), Version);
                if (Directory.Exists(target)) Directory.Delete(target, true);
                Directory.Move(partial, target);
            }
            catch (Exception ex)
            {
                error = ex.Message;
                try { if (Directory.Exists(partial)) Directory.Delete(partial, true); } catch { }
            }
            if (splash != null) splash.Finish();
        });
        worker.IsBackground = true;
        worker.Start();
        if (splash != null) Application.Run(splash);
        worker.Join();
        return error;
    }

    static void RemoveOldVersions(string runtimeRoot, string keep)
    {
        try
        {
            foreach (string dir in Directory.GetDirectories(runtimeRoot))
            {
                if (string.Equals(dir, keep, StringComparison.OrdinalIgnoreCase)) continue;
                try { Directory.Delete(dir, true); } catch { } // in use by a running copy: try next time
            }
        }
        catch { }
    }

    static string JoinArgs(string[] args)
    {
        StringBuilder sb = new StringBuilder();
        foreach (string a in args)
        {
            if (sb.Length > 0) sb.Append(' ');
            if (a.Length > 0 && a.IndexOfAny(new char[] { ' ', '\t', '"' }) < 0) sb.Append(a);
            else sb.Append('"').Append(a.Replace("\"", "\\\"")).Append('"');
        }
        return sb.ToString();
    }
}

class Splash : Form
{
    static readonly Color Bg = Color.FromArgb(0x13, 0x14, 0x18);
    static readonly Color Border = Color.FromArgb(0x2E, 0x32, 0x39);
    static readonly Color Track = Color.FromArgb(0x29, 0x2C, 0x33);
    static readonly Color Accent = Color.FromArgb(0xE9, 0xB3, 0x5F);
    static readonly Color Text1 = Color.FromArgb(0xEE, 0xE8, 0xDE);
    static readonly Color Text2 = Color.FromArgb(0xA3, 0x9E, 0x95);
    double progress;

    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);

    public Splash()
    {
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(380, 116);
        BackColor = Bg;
        ShowInTaskbar = true;
        Text = "Readlit";
        try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch { }
        DoubleBuffered = true;
        TopMost = true;
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        int small = 3; // DWMWCP_ROUNDSMALL on Windows 11
        try { DwmSetWindowAttribute(Handle, 33, ref small, 4); } catch { }
    }

    public void SetProgress(double p)
    {
        if (p - progress < 0.005 && p < 1) return;
        progress = p;
        try { BeginInvoke((MethodInvoker)delegate { Invalidate(); }); } catch { }
    }

    public void Finish()
    {
        try { BeginInvoke((MethodInvoker)delegate { Close(); }); } catch { }
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        Graphics g = e.Graphics;
        g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.ClearTypeGridFit;
        using (Pen pen = new Pen(Border)) g.DrawRectangle(pen, 0, 0, ClientSize.Width - 1, ClientSize.Height - 1);
        using (Font title = new Font("Bahnschrift SemiBold", 14f))
        using (Font sub = new Font("Segoe UI", 9f))
        using (Brush t1 = new SolidBrush(Text1))
        using (Brush t2 = new SolidBrush(Text2))
        {
            g.DrawString("Readlit", title, t1, 22, 20);
            g.DrawString("Setting up for the first time. This only happens once.", sub, t2, 24, 52);
            g.DrawString(((int)(progress * 100)).ToString() + "%", sub, t2, ClientSize.Width - 58, 24);
        }
        Rectangle track = new Rectangle(24, 86, ClientSize.Width - 48, 4);
        using (Brush b = new SolidBrush(Track)) g.FillRectangle(b, track);
        using (Brush b = new SolidBrush(Accent))
            g.FillRectangle(b, new Rectangle(track.X, track.Y, (int)(track.Width * progress), track.Height));
    }
}
