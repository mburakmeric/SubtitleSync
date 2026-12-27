using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

internal static class Launcher
{
    [STAThread]
    private static int Main()
    {
        try
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string app = Path.Combine(root, "app.py");
            if (!File.Exists(app))
                throw new FileNotFoundException("app.py must be in the same folder as SubtitleSync.exe.", app);

            string env = Environment.GetEnvironmentVariable("SUBTITLE_SYNC_ENV");
            if (String.IsNullOrWhiteSpace(env))
                env = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "miniconda3", "envs", "codex-dev");
            string python = Path.Combine(env, "python.exe");
            bool useEnv = File.Exists(python);
            if (!useEnv) python = "python.exe";

            var info = new ProcessStartInfo
            {
                FileName = python,
                Arguments = "\"" + app + "\"",
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardError = true,
                RedirectStandardOutput = true
            };
            if (useEnv)
            {
                string path = info.EnvironmentVariables["PATH"] ?? "";
                info.EnvironmentVariables["PATH"] = env + ";" + Path.Combine(env, "Library", "bin") + ";" + Path.Combine(env, "Scripts") + ";" + path;
            }

            var output = new StringBuilder();
            using (var proc = new Process())
            {
                proc.StartInfo = info;
                proc.ErrorDataReceived += (sender, e) => { if (e.Data != null) lock(output) output.AppendLine(e.Data); };
                proc.OutputDataReceived += (sender, e) => { if (e.Data != null) lock(output) output.AppendLine(e.Data); };
                proc.Start();
                proc.BeginErrorReadLine();
                proc.BeginOutputReadLine();
                proc.WaitForExit();
                if (proc.ExitCode != 0)
                {
                    string details;
                    lock(output) details = output.ToString();
                    MessageBox.Show("Subtitle Sync could not start or encountered an error.\n\n" +
                        details, "Subtitle Sync", MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                return proc.ExitCode;
            }
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, "Subtitle Sync", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
