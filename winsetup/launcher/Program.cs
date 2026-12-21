using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace NexusBILauncher
{
    internal static class NativeMethods
    {
        public const int JobObjectExtendedLimitInformation = 9;
        public const uint JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000;

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        public static extern IntPtr CreateJobObject(IntPtr lpJobAttributes, string lpName);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool SetInformationJobObject(IntPtr hJob, int infoType, IntPtr lpJobObjectInfo, uint cbJobObjectInfoLength);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool AssignProcessToJobObject(IntPtr hJob, IntPtr hProcess);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool CloseHandle(IntPtr hObject);

        [DllImport("kernel32.dll", CharSet = CharSet.Auto, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool GlobalMemoryStatusEx([In, Out] MEMORYSTATUSEX lpBuffer);

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
        public class MEMORYSTATUSEX
        {
            public uint dwLength;
            public uint dwMemoryLoad;
            public ulong ullTotalPhys;
            public ulong ullAvailPhys;
            public ulong ullTotalPageFile;
            public ulong ullAvailPageFile;
            public ulong ullTotalVirtual;
            public ulong ullAvailVirtual;
            public ulong ullAvailExtendedVirtual;

            public MEMORYSTATUSEX()
            {
                this.dwLength = (uint)Marshal.SizeOf(typeof(MEMORYSTATUSEX));
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct JOBOBJECT_BASIC_LIMIT_INFORMATION
        {
            public long PerProcessUserTimeLimit;
            public long PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize;
            public UIntPtr MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass;
            public uint SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct IO_COUNTERS
        {
            public ulong ReadOperationCount;
            public ulong WriteOperationCount;
            public ulong OtherOperationCount;
            public ulong ReadTransferCount;
            public ulong WriteTransferCount;
            public ulong OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        {
            public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
            public IO_COUNTERS IoInfo;
            public UIntPtr ProcessMemoryLimit;
            public UIntPtr JobMemoryLimit;
            public UIntPtr PeakProcessMemoryUsed;
            public UIntPtr PeakJobMemoryUsed;
        }
    }

    internal sealed class JobTracker : IDisposable
    {
        private IntPtr _jobHandle;

        public JobTracker()
        {
            _jobHandle = NativeMethods.CreateJobObject(IntPtr.Zero, null);
            if (_jobHandle == IntPtr.Zero) return;

            var info = new NativeMethods.JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
            info.BasicLimitInformation.LimitFlags = NativeMethods.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            int length = Marshal.SizeOf(typeof(NativeMethods.JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
            IntPtr ptr = Marshal.AllocHGlobal(length);
            try
            {
                Marshal.StructureToPtr(info, ptr, false);
                NativeMethods.SetInformationJobObject(_jobHandle, NativeMethods.JobObjectExtendedLimitInformation, ptr, (uint)length);
            }
            finally
            {
                Marshal.FreeHGlobal(ptr);
            }
        }

        public void AddProcess(Process process)
        {
            if (_jobHandle != IntPtr.Zero && process != null && !process.HasExited)
            {
                try { NativeMethods.AssignProcessToJobObject(_jobHandle, process.Handle); }
                catch { }
            }
        }

        public void Dispose()
        {
            if (_jobHandle != IntPtr.Zero)
            {
                NativeMethods.CloseHandle(_jobHandle);
                _jobHandle = IntPtr.Zero;
            }
        }
    }

    internal sealed class SecretBundle
    {
        public string JwtSecret;
        public string CredKey;
    }

    internal sealed class HardwareProfile
    {
        public int CpuCores;
        public int TotalRamGb;
        public string DuckDbMemoryLimit;
        public int DuckDbThreads;
        public int QueryMaxConcurrency;

        public static HardwareProfile Detect()
        {
            int cores = Math.Max(1, Environment.ProcessorCount);
            int totalGb = 8;
            try
            {
                var mem = new NativeMethods.MEMORYSTATUSEX();
                if (NativeMethods.GlobalMemoryStatusEx(mem) && mem.ullTotalPhys > 0)
                {
                    totalGb = Math.Max(2, (int)Math.Round(mem.ullTotalPhys / (1024.0 * 1024.0 * 1024.0)));
                }
            }
            catch { }

            int duckGb = Math.Max(2, Math.Min(12, totalGb / 2));
            int duckThreads = Math.Max(1, Math.Min(16, cores));
            int maxConc = Math.Max(12, Math.Min(24, cores * 2));

            return new HardwareProfile
            {
                CpuCores = cores,
                TotalRamGb = totalGb,
                DuckDbMemoryLimit = string.Format("{0}GB", duckGb),
                DuckDbThreads = duckThreads,
                QueryMaxConcurrency = maxConc
            };
        }
    }

    public sealed class ServerConfig
    {
        public string mode { get; set; }
        public string data_root { get; set; }
        public string listen_host { get; set; }
        public string advertised_ip { get; set; }
        public int web_port { get; set; }
        public int secondary_port { get; set; }
        public bool open_firewall { get; set; }
        public string extra_cors_origins { get; set; }

        public ServerConfig()
        {
            mode = "desktop";
            data_root = "";
            listen_host = "127.0.0.1";
            advertised_ip = "127.0.0.1";
            web_port = 0;
            secondary_port = 0;
            open_firewall = false;
            extra_cors_origins = "";
        }

        public bool IsServerMode()
        {
            return string.Equals(mode, "server", StringComparison.OrdinalIgnoreCase);
        }

        public string ResolveDataRoot()
        {
            if (!string.IsNullOrWhiteSpace(data_root))
            {
                return Environment.ExpandEnvironmentVariables(data_root.Trim());
            }
            if (IsServerMode())
            {
                return Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
                    "NexusBI");
            }
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "NexusBI");
        }
    }

    internal static class NetworkHelper
    {
        public static string DetectPrimaryLanIp()
        {
            string fallbackCandidate = "";
            try
            {
                NetworkInterface[] nics = NetworkInterface.GetAllNetworkInterfaces();
                foreach (NetworkInterface nic in nics)
                {
                    if (nic.OperationalStatus != OperationalStatus.Up) continue;
                    if (nic.NetworkInterfaceType == NetworkInterfaceType.Loopback ||
                        nic.NetworkInterfaceType == NetworkInterfaceType.Tunnel) continue;

                    IPInterfaceProperties props = nic.GetIPProperties();
                    if (props == null) continue;
                    bool hasGateway = props.GatewayAddresses != null && props.GatewayAddresses.Count > 0;

                    foreach (UnicastIPAddressInformation uni in props.UnicastAddresses)
                    {
                        if (uni.Address == null || uni.Address.AddressFamily != AddressFamily.InterNetwork) continue;
                        string ip = uni.Address.ToString();
                        if (ip.StartsWith("127.", StringComparison.Ordinal) ||
                            ip.StartsWith("169.254.", StringComparison.Ordinal)) continue;
                        if (hasGateway) return ip;
                        if (string.IsNullOrEmpty(fallbackCandidate)) fallbackCandidate = ip;
                    }
                }
            }
            catch { }

            if (!string.IsNullOrEmpty(fallbackCandidate)) return fallbackCandidate;
            return "127.0.0.1";
        }

        public static List<string> GetAllLocalIpv4s()
        {
            var ips = new List<string>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            try
            {
                NetworkInterface[] nics = NetworkInterface.GetAllNetworkInterfaces();
                foreach (NetworkInterface nic in nics)
                {
                    if (nic.OperationalStatus != OperationalStatus.Up) continue;
                    IPInterfaceProperties props = nic.GetIPProperties();
                    if (props == null) continue;
                    foreach (UnicastIPAddressInformation uni in props.UnicastAddresses)
                    {
                        if (uni.Address == null || uni.Address.AddressFamily != AddressFamily.InterNetwork) continue;
                        string ip = uni.Address.ToString();
                        if (ip.StartsWith("169.254.", StringComparison.Ordinal)) continue;
                        if (seen.Add(ip)) ips.Add(ip);
                    }
                }
            }
            catch { }
            if (seen.Add("127.0.0.1")) ips.Add("127.0.0.1");
            return ips;
        }

        public static string BuildCorsOrigins(ServerConfig cfg, int primaryPort, int secondaryPort)
        {
            var origins = new List<string>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var hosts = new List<string>();

            Action<string> addOrigin = delegate(string origin)
            {
                if (!string.IsNullOrWhiteSpace(origin) && seen.Add(origin.Trim()))
                {
                    origins.Add(origin.Trim());
                }
            };

            Action<string> addHostOrigins = delegate(string host)
            {
                if (string.IsNullOrWhiteSpace(host)) return;
                string h = host.Trim();
                if (h == "0.0.0.0" || h == "::") return;
                if (primaryPort > 0)
                {
                    addOrigin(string.Format("http://{0}:{1}", h, primaryPort));
                    addOrigin(string.Format("https://{0}:{1}", h, primaryPort));
                }
                if (secondaryPort > 0)
                {
                    if (secondaryPort == 80)
                    {
                        addOrigin(string.Format("http://{0}", h));
                    }
                    else
                    {
                        addOrigin(string.Format("http://{0}:{1}", h, secondaryPort));
                    }
                    addOrigin(string.Format("https://{0}", h));
                }
                addOrigin(string.Format("http://{0}", h));
                addOrigin(string.Format("https://{0}", h));
            };

            hosts.Add("localhost");
            hosts.Add("127.0.0.1");
            if (!string.IsNullOrWhiteSpace(cfg.advertised_ip)) hosts.Add(cfg.advertised_ip);
            try { hosts.Add(Dns.GetHostName()); } catch { }
            foreach (string ip in GetAllLocalIpv4s()) hosts.Add(ip);

            foreach (string h in hosts) addHostOrigins(h);

            if (!string.IsNullOrWhiteSpace(cfg.extra_cors_origins))
            {
                string[] parts = cfg.extra_cors_origins.Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries);
                foreach (string p in parts) addOrigin(p);
            }

            return string.Join(",", origins.ToArray());
        }
    }

    internal static class ConfigStore
    {
        public static ServerConfig LoadConfig(string appRoot)
        {
            var serializer = new JavaScriptSerializer();
            ServerConfig cfg = new ServerConfig();

            string installCfgPath = Path.Combine(appRoot, "install_mode.json");
            if (File.Exists(installCfgPath))
            {
                try
                {
                    string raw = File.ReadAllText(installCfgPath, Encoding.UTF8).TrimStart('\uFEFF');
                    ServerConfig parsed = serializer.Deserialize<ServerConfig>(raw);
                    if (parsed != null) cfg = parsed;
                }
                catch { }
            }

            string dataCfgPath = Path.Combine(cfg.ResolveDataRoot(), "config", "server_config.json");
            if (File.Exists(dataCfgPath))
            {
                try
                {
                    string raw2 = File.ReadAllText(dataCfgPath, Encoding.UTF8).TrimStart('\uFEFF');
                    ServerConfig parsed2 = serializer.Deserialize<ServerConfig>(raw2);
                    if (parsed2 != null) cfg = parsed2;
                }
                catch { }
            }

            if (cfg.IsServerMode())
            {
                if (string.IsNullOrWhiteSpace(cfg.listen_host)) cfg.listen_host = "0.0.0.0";
                if (cfg.web_port <= 0) cfg.web_port = 3000;
                if (string.IsNullOrWhiteSpace(cfg.advertised_ip) || cfg.advertised_ip == "127.0.0.1")
                {
                    string detected = NetworkHelper.DetectPrimaryLanIp();
                    if (!string.IsNullOrEmpty(detected)) cfg.advertised_ip = detected;
                }
            }
            else
            {
                cfg.mode = "desktop";
                if (string.IsNullOrWhiteSpace(cfg.listen_host)) cfg.listen_host = "127.0.0.1";
                if (string.IsNullOrWhiteSpace(cfg.advertised_ip)) cfg.advertised_ip = "127.0.0.1";
            }
            return cfg;
        }

        public static void SaveConfig(string appRoot, ServerConfig cfg)
        {
            var serializer = new JavaScriptSerializer();
            string json = serializer.Serialize(cfg);
            Encoding utf8NoBom = new UTF8Encoding(false);

            string installCfgPath = Path.Combine(appRoot, "install_mode.json");
            File.WriteAllText(installCfgPath, json, utf8NoBom);

            string dataRoot = cfg.ResolveDataRoot();
            string configDir = Path.Combine(dataRoot, "config");
            Directory.CreateDirectory(configDir);
            string dataCfgPath = Path.Combine(configDir, "server_config.json");
            File.WriteAllText(dataCfgPath, json, utf8NoBom);
        }
    }

    internal static class SecurityHelper
    {
        public static void ApplyDirectoryAcl(string dirPath, bool serverMode)
        {
            try
            {
                var sec = new DirectorySecurity();
                sec.SetAccessRuleProtection(true, false);
                sec.AddAccessRule(new FileSystemAccessRule(
                    new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                    FileSystemRights.FullControl,
                    InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                    PropagationFlags.None,
                    AccessControlType.Allow));

                if (serverMode)
                {
                    sec.AddAccessRule(new FileSystemAccessRule(
                        new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null),
                        FileSystemRights.FullControl,
                        InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                        PropagationFlags.None,
                        AccessControlType.Allow));
                }
                else
                {
                    var identity = WindowsIdentity.GetCurrent();
                    if (identity != null && identity.User != null)
                    {
                        sec.AddAccessRule(new FileSystemAccessRule(
                            identity.User,
                            FileSystemRights.FullControl,
                            InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                            PropagationFlags.None,
                            AccessControlType.Allow));
                    }
                }
                Directory.SetAccessControl(dirPath, sec);
            }
            catch { }
        }

        public static void ApplyFileAcl(string filePath, bool serverMode)
        {
            try
            {
                var sec = new FileSecurity();
                sec.SetAccessRuleProtection(true, false);
                sec.AddAccessRule(new FileSystemAccessRule(
                    new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                    FileSystemRights.FullControl,
                    AccessControlType.Allow));

                if (serverMode)
                {
                    sec.AddAccessRule(new FileSystemAccessRule(
                        new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null),
                        FileSystemRights.FullControl,
                        AccessControlType.Allow));
                }
                else
                {
                    var identity = WindowsIdentity.GetCurrent();
                    if (identity != null && identity.User != null)
                    {
                        sec.AddAccessRule(new FileSystemAccessRule(
                            identity.User,
                            FileSystemRights.FullControl,
                            AccessControlType.Allow));
                    }
                }
                File.SetAccessControl(filePath, sec);
            }
            catch { }
        }

        public static SecretBundle LoadOrGenerateDpapiSecrets(string configDir, bool serverMode)
        {
            DataProtectionScope scope = serverMode
                ? DataProtectionScope.LocalMachine
                : DataProtectionScope.CurrentUser;
            string dpapiPath = Path.Combine(configDir, "secrets.dpapi");
            if (File.Exists(dpapiPath))
            {
                try
                {
                    byte[] enc = File.ReadAllBytes(dpapiPath);
                    byte[] plain = ProtectedData.Unprotect(enc, null, scope);
                    string text = Encoding.UTF8.GetString(plain);
                    string[] lines = text.Split(new[] { '\n', '\r' }, StringSplitOptions.RemoveEmptyEntries);
                    if (lines.Length >= 2 && lines[0].Length >= 32 && lines[1].Length >= 32)
                    {
                        return new SecretBundle { JwtSecret = lines[0], CredKey = lines[1] };
                    }
                }
                catch { }
            }

            string jwtSecret = GenerateUrlSafeBytes(48);
            string credKey = GenerateBase64Bytes(32);
            byte[] raw = Encoding.UTF8.GetBytes(jwtSecret + "\n" + credKey + "\n");
            byte[] encrypted = ProtectedData.Protect(raw, null, scope);
            File.WriteAllBytes(dpapiPath, encrypted);
            ApplyFileAcl(dpapiPath, serverMode);

            return new SecretBundle { JwtSecret = jwtSecret, CredKey = credKey };
        }

        public static string GenerateUrlSafeBytes(int count)
        {
            byte[] buf = new byte[count];
            using (var rng = new RNGCryptoServiceProvider())
            {
                rng.GetBytes(buf);
            }
            return Convert.ToBase64String(buf).Replace("+", "-").Replace("/", "_").TrimEnd('=');
        }

        public static string GenerateBase64Bytes(int count)
        {
            byte[] buf = new byte[count];
            using (var rng = new RNGCryptoServiceProvider())
            {
                rng.GetBytes(buf);
            }
            return Convert.ToBase64String(buf);
        }
    }

    internal sealed class NexusRuntimeHost : IDisposable
    {
        private readonly string _appRoot;
        private readonly ServerConfig _cfg;
        private readonly string _dataRoot;
        private readonly string _dataDir;
        private readonly string _configDir;
        private readonly string _logsDir;
        private readonly string _runtimeDir;
        private readonly string _stateFile;
        private readonly string _setupTokenFile;
        private readonly bool _serverMode;
        private readonly Action<string> _onStatus;
        private readonly Action<string> _onChildStopped;

        private JobTracker _jobTracker;
        private Process _backendProc;
        private Process _gatewayProc;
        private StreamWriter _backendLogWriter;
        private StreamWriter _gatewayLogWriter;
        private StreamWriter _serviceLogWriter;
        private Thread _watchdogThread;

        private int _backendPort;
        private int _nextPort;
        private int _uiPort;
        private string _localHealthBase = "";
        private string _publicUrl = "";
        private string _ephemeralSetupToken = "";
        private string _controlToken = "";
        private volatile bool _stopping = false;
        private volatile bool _restarting = false;

        public string PublicUrl { get { return _publicUrl; } }
        public string LocalHealthBase { get { return _localHealthBase; } }
        public string EphemeralSetupToken { get { return _ephemeralSetupToken; } }
        public string DataDir { get { return _dataDir; } }
        public string LogsDir { get { return _logsDir; } }
        public int UiPort { get { return _uiPort; } }

        public NexusRuntimeHost(string appRoot, ServerConfig cfg, Action<string> onStatus, Action<string> onChildStopped)
        {
            _appRoot = appRoot;
            _cfg = cfg;
            _serverMode = cfg.IsServerMode();
            _dataRoot = cfg.ResolveDataRoot();
            _dataDir = Path.Combine(_dataRoot, "data");
            _configDir = Path.Combine(_dataRoot, "config");
            _logsDir = Path.Combine(_dataRoot, "logs");
            _runtimeDir = Path.Combine(_dataRoot, "runtime");
            _stateFile = Path.Combine(_runtimeDir, "state.json");
            _setupTokenFile = Path.Combine(_configDir, "setup_token.txt");
            _onStatus = onStatus;
            _onChildStopped = onChildStopped;
        }

        private void LogService(string msg)
        {
            string line = string.Format("[{0:yyyy-MM-dd HH:mm:ss}] {1}", DateTime.Now, msg);
            try
            {
                if (_serviceLogWriter != null) _serviceLogWriter.WriteLine(line);
            }
            catch { }
        }

        private void EnsureDirectories()
        {
            Directory.CreateDirectory(_dataRoot);
            Directory.CreateDirectory(_dataDir);
            Directory.CreateDirectory(Path.Combine(_dataDir, "uploads"));
            Directory.CreateDirectory(Path.Combine(_dataDir, "exports"));
            Directory.CreateDirectory(_configDir);
            Directory.CreateDirectory(_logsDir);
            Directory.CreateDirectory(_runtimeDir);

            SecurityHelper.ApplyDirectoryAcl(_configDir, _serverMode);
            SecurityHelper.ApplyDirectoryAcl(_dataDir, _serverMode);
        }

        private static StreamWriter OpenRotatingLog(string logsDir, string filename)
        {
            string fullPath = Path.Combine(logsDir, filename);
            try
            {
                if (File.Exists(fullPath) && new FileInfo(fullPath).Length > 10 * 1024 * 1024)
                {
                    string prev = fullPath + ".old";
                    if (File.Exists(prev)) File.Delete(prev);
                    File.Move(fullPath, prev);
                }
            }
            catch { }
            return new StreamWriter(new FileStream(fullPath, FileMode.Append, FileAccess.Write, FileShare.ReadWrite), new UTF8Encoding(false)) { AutoFlush = true };
        }

        private static bool IsPortFree(IPAddress bindAddr, int port)
        {
            TcpListener listener = null;
            try
            {
                listener = new TcpListener(bindAddr, port);
                listener.Start();
                return true;
            }
            catch
            {
                return false;
            }
            finally
            {
                if (listener != null)
                {
                    try { listener.Stop(); } catch { }
                }
            }
        }

        private static int FindFreeLoopbackPort(int preferredPort, HashSet<int> avoid)
        {
            if (!avoid.Contains(preferredPort) && IsPortFree(IPAddress.Loopback, preferredPort))
            {
                avoid.Add(preferredPort);
                return preferredPort;
            }
            for (int attempt = 0; attempt < 20; attempt++)
            {
                var listener = new TcpListener(IPAddress.Loopback, 0);
                listener.Start();
                int port = ((IPEndPoint)listener.LocalEndpoint).Port;
                listener.Stop();
                if (!avoid.Contains(port))
                {
                    avoid.Add(port);
                    return port;
                }
            }
            throw new InvalidOperationException("Unable to find an available local TCP port.");
        }

        private static bool WaitForPortFree(IPAddress addr, int port, int maxWaitMs)
        {
            DateTime deadline = DateTime.UtcNow.AddMilliseconds(maxWaitMs);
            while (DateTime.UtcNow < deadline)
            {
                if (IsPortFree(addr, port)) return true;
                Thread.Sleep(250);
            }
            return IsPortFree(addr, port);
        }

        public void Start()
        {
            EnsureDirectories();
            if (_serviceLogWriter == null)
            {
                _serviceLogWriter = OpenRotatingLog(_logsDir, "service.log");
            }
            StartStackOnce(true);

            _watchdogThread = new Thread(WatchdogLoop) { IsBackground = true };
            _watchdogThread.Start();
        }

        private void StartStackOnce(bool failHardOnError)
        {
            if (_stopping) return;

            UpdateStatus("Preparing security keys, hardware profile, and ports...");
            SecretBundle secrets = SecurityHelper.LoadOrGenerateDpapiSecrets(_configDir, _serverMode);
            HardwareProfile hw = HardwareProfile.Detect();

            if (string.IsNullOrEmpty(_ephemeralSetupToken))
            {
                _ephemeralSetupToken = SecurityHelper.GenerateUrlSafeBytes(24);
            }
            _controlToken = SecurityHelper.GenerateUrlSafeBytes(24);

            var usedPorts = new HashSet<int>();
            _backendPort = FindFreeLoopbackPort(18080, usedPorts);
            _nextPort = FindFreeLoopbackPort(18001, usedPorts);

            string listenHost = _serverMode ? (_cfg.listen_host ?? "0.0.0.0") : "127.0.0.1";
            if (_serverMode && _cfg.web_port > 0)
            {
                IPAddress bindAddr = (listenHost == "0.0.0.0") ? IPAddress.Any : IPAddress.Loopback;
                if (!WaitForPortFree(bindAddr, _cfg.web_port, 5000))
                {
                    throw new InvalidOperationException(string.Format(
                        "Configured web port {0} is already in use by another process on {1}.",
                        _cfg.web_port, listenHost));
                }
                _uiPort = _cfg.web_port;
                usedPorts.Add(_uiPort);
            }
            else
            {
                _uiPort = FindFreeLoopbackPort(18000, usedPorts);
            }

            string hostDisplay = _serverMode
                ? (string.IsNullOrWhiteSpace(_cfg.advertised_ip) ? NetworkHelper.DetectPrimaryLanIp() : _cfg.advertised_ip.Trim())
                : "127.0.0.1";
            _localHealthBase = string.Format("http://127.0.0.1:{0}", _uiPort);
            _publicUrl = string.Format("http://{0}:{1}", hostDisplay, _uiPort);

            string pythonExe = Path.Combine(_appRoot, "runtime", "python", "python.exe");
            string backendDir = Path.Combine(_appRoot, "backend");
            string nodeExe = Path.Combine(_appRoot, "runtime", "node", "node.exe");
            string gatewayJs = Path.Combine(_appRoot, "runtime", "web_gateway.mjs");
            string standaloneDir = Path.Combine(_appRoot, "frontend", ".next", "standalone");

            if (!File.Exists(pythonExe)) throw new FileNotFoundException("Bundled Python runtime missing", pythonExe);
            if (!File.Exists(nodeExe)) throw new FileNotFoundException("Bundled Node.js runtime missing", nodeExe);
            if (!File.Exists(gatewayJs)) throw new FileNotFoundException("Web gateway script missing", gatewayJs);
            if (!File.Exists(Path.Combine(standaloneDir, "server.js"))) throw new FileNotFoundException("Standalone Next.js server.js missing", standaloneDir);

            _jobTracker = new JobTracker();
            if (_backendLogWriter == null) _backendLogWriter = OpenRotatingLog(_logsDir, "backend.log");
            if (_gatewayLogWriter == null) _gatewayLogWriter = OpenRotatingLog(_logsDir, "frontend.log");

            int secPort = (_serverMode && _cfg.secondary_port > 0 && _cfg.secondary_port != _uiPort) ? _cfg.secondary_port : 0;
            string corsOrigins = NetworkHelper.BuildCorsOrigins(_cfg, _uiPort, secPort);

            LogService(string.Format(
                "Starting NexusBI ({0} mode) | Host={1} | Port={2} | SecondaryPort={3} | CPU={4} | RAM={5}GB | DuckDB={6} / {7} threads",
                _serverMode ? "SERVER" : "DESKTOP", listenHost, _uiPort, secPort, hw.CpuCores, hw.TotalRamGb, hw.DuckDbMemoryLimit, hw.DuckDbThreads));

            UpdateStatus("Preparing analytical database schema...");
            var migInfo = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = "-m app.db_migrate",
                WorkingDirectory = backendDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            };
            ApplyBackendEnv(migInfo, secrets, hw, corsOrigins, false);

            using (var migProc = Process.Start(migInfo))
            {
                string migOut = migProc.StandardOutput.ReadToEnd() + "\n" + migProc.StandardError.ReadToEnd();
                migProc.WaitForExit();
                if (_backendLogWriter != null && !string.IsNullOrWhiteSpace(migOut))
                {
                    _backendLogWriter.WriteLine(migOut.Trim());
                }
                if (migProc.ExitCode != 0)
                {
                    throw new Exception("Database schema migration failed: " + migOut);
                }
            }

            UpdateStatus("Starting analytical warehouse & BI API service...");
            var pyInfo = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = string.Format("-m uvicorn app.main:app --host 127.0.0.1 --port {0}", _backendPort),
                WorkingDirectory = backendDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            };
            ApplyBackendEnv(pyInfo, secrets, hw, corsOrigins, true);

            _backendProc = new Process { StartInfo = pyInfo, EnableRaisingEvents = true };
            _backendProc.OutputDataReceived += delegate(object s, DataReceivedEventArgs e)
            {
                if (e.Data != null && _backendLogWriter != null) _backendLogWriter.WriteLine(e.Data);
            };
            _backendProc.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e)
            {
                if (e.Data != null && _backendLogWriter != null) _backendLogWriter.WriteLine(e.Data);
            };
            _backendProc.Start();
            _backendProc.BeginOutputReadLine();
            _backendProc.BeginErrorReadLine();
            _jobTracker.AddProcess(_backendProc);

            UpdateStatus("Starting BI web gateway...");
            var nodeInfo = new ProcessStartInfo
            {
                FileName = nodeExe,
                Arguments = string.Format("\"{0}\"", gatewayJs),
                WorkingDirectory = standaloneDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            };
            nodeInfo.EnvironmentVariables["NODE_ENV"] = "production";
            nodeInfo.EnvironmentVariables["HOSTNAME"] = listenHost;
            nodeInfo.EnvironmentVariables["PORT"] = _uiPort.ToString();
            nodeInfo.EnvironmentVariables["SECONDARY_PORT"] = secPort.ToString();
            nodeInfo.EnvironmentVariables["NEXT_INTERNAL_PORT"] = _nextPort.ToString();
            nodeInfo.EnvironmentVariables["BACKEND_INTERNAL_URL"] = string.Format("http://127.0.0.1:{0}", _backendPort);
            nodeInfo.EnvironmentVariables["STANDALONE_DIR"] = standaloneDir;
            nodeInfo.EnvironmentVariables["GATEWAY_CONTROL_TOKEN"] = _controlToken;

            _gatewayProc = new Process { StartInfo = nodeInfo, EnableRaisingEvents = true };
            _gatewayProc.OutputDataReceived += delegate(object s, DataReceivedEventArgs e)
            {
                if (e.Data != null && _gatewayLogWriter != null) _gatewayLogWriter.WriteLine(e.Data);
            };
            _gatewayProc.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e)
            {
                if (e.Data != null && _gatewayLogWriter != null) _gatewayLogWriter.WriteLine(e.Data);
            };
            _gatewayProc.Start();
            _gatewayProc.BeginOutputReadLine();
            _gatewayProc.BeginErrorReadLine();
            _jobTracker.AddProcess(_gatewayProc);

            UpdateStatus("Waiting for health checks...");
            if (!WaitUntilHealthy(90))
            {
                if (failHardOnError)
                {
                    throw new Exception("One or more NexusBI services failed to start within 90 seconds.");
                }
                return;
            }

            WriteRuntimeState(hostDisplay, secPort);
            SyncSetupTokenState();
            if (_serverMode)
            {
                WriteServerAccessGuide(hostDisplay, _uiPort, secPort, hw);
            }
            LogService("NexusBI services healthy at " + _publicUrl);
        }

        private void ApplyBackendEnv(ProcessStartInfo psi, SecretBundle secrets, HardwareProfile hw, string corsOrigins, bool includeRuntimeTokens)
        {
            psi.EnvironmentVariables["ENVIRONMENT"] = "production";
            psi.EnvironmentVariables["BI_DATA_DIR"] = _dataDir;
            psi.EnvironmentVariables["BI_SEED_DEMO_USERS"] = "0";
            psi.EnvironmentVariables["BI_REQUIRE_GENERATED_SECRETS"] = "1";
            psi.EnvironmentVariables["BI_JWT_SECRET"] = secrets.JwtSecret;
            psi.EnvironmentVariables["BI_CRED_KEY"] = secrets.CredKey;
            psi.EnvironmentVariables["BI_CORS_ORIGINS"] = corsOrigins;
            psi.EnvironmentVariables["BI_COOKIE_SECURE"] = "auto";
            psi.EnvironmentVariables["TRUST_PROXY_HEADERS"] = "1";
            psi.EnvironmentVariables["TRUSTED_PROXY_IPS"] = "127.0.0.1,::1";
            psi.EnvironmentVariables["DUCKDB_MEMORY_LIMIT"] = hw.DuckDbMemoryLimit;
            psi.EnvironmentVariables["DUCKDB_THREADS"] = hw.DuckDbThreads.ToString();
            psi.EnvironmentVariables["QUERY_MAX_CONCURRENCY"] = hw.QueryMaxConcurrency.ToString();
            psi.EnvironmentVariables["ETL_RUN_TIMEOUT_SECONDS"] = "300";
            psi.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
            psi.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
            if (includeRuntimeTokens)
            {
                psi.EnvironmentVariables["BI_INITIAL_SETUP_TOKEN"] = _ephemeralSetupToken;
                psi.EnvironmentVariables["BI_DESKTOP_CONTROL_TOKEN"] = _controlToken;
            }
        }

        private void UpdateStatus(string text)
        {
            if (_onStatus != null)
            {
                try { _onStatus(text); } catch { }
            }
        }

        private bool WaitUntilHealthy(int timeoutSeconds)
        {
            DateTime deadline = DateTime.UtcNow.AddSeconds(timeoutSeconds);
            while (DateTime.UtcNow < deadline && !_stopping)
            {
                if (_backendProc == null || _backendProc.HasExited) return false;
                if (_gatewayProc == null || _gatewayProc.HasExited) return false;

                if (HttpGetOk(string.Format("http://127.0.0.1:{0}/__gateway/health", _uiPort)) &&
                    HttpGetOk(string.Format("http://127.0.0.1:{0}/api/v1/health", _uiPort)))
                {
                    return true;
                }
                Thread.Sleep(400);
            }
            return false;
        }

        public static bool HttpGetOk(string url)
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(url);
                req.Method = "GET";
                req.Timeout = 1500;
                req.Proxy = null;
                using (var resp = (HttpWebResponse)req.GetResponse())
                {
                    return ((int)resp.StatusCode >= 200 && (int)resp.StatusCode < 300);
                }
            }
            catch
            {
                return false;
            }
        }

        public static bool QueryNeedsInitialSetup(string healthBase)
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(healthBase + "/api/v1/auth/status");
                req.Method = "GET";
                req.Timeout = 3000;
                req.Proxy = null;
                using (var resp = (HttpWebResponse)req.GetResponse())
                using (var sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                {
                    string json = sr.ReadToEnd();
                    return json.IndexOf("\"needs_initial_setup\":true", StringComparison.OrdinalIgnoreCase) >= 0 ||
                           json.IndexOf("\"needs_initial_setup\": true", StringComparison.OrdinalIgnoreCase) >= 0;
                }
            }
            catch
            {
                return false;
            }
        }

        private void SyncSetupTokenState()
        {
            try
            {
                if (QueryNeedsInitialSetup(_localHealthBase))
                {
                    File.WriteAllText(_setupTokenFile, _ephemeralSetupToken, new UTF8Encoding(false));
                    SecurityHelper.ApplyFileAcl(_setupTokenFile, _serverMode);
                }
                else
                {
                    if (File.Exists(_setupTokenFile)) File.Delete(_setupTokenFile);
                }
            }
            catch { }
        }

        private void WriteRuntimeState(string hostDisplay, int secPort)
        {
            try
            {
                var serializer = new JavaScriptSerializer();
                var payload = new Dictionary<string, object>();
                payload["ui_url"] = _publicUrl;
                payload["local_url"] = _localHealthBase;
                payload["ui_port"] = _uiPort;
                payload["secondary_port"] = secPort;
                payload["backend_port"] = _backendPort;
                payload["host"] = hostDisplay;
                payload["mode"] = _serverMode ? "server" : "desktop";
                payload["pid"] = Process.GetCurrentProcess().Id;
                File.WriteAllText(_stateFile, serializer.Serialize(payload), new UTF8Encoding(false));
            }
            catch { }
        }

        private void WriteServerAccessGuide(string hostDisplay, int primaryPort, int secPort, HardwareProfile hw)
        {
            try
            {
                string guidePath = Path.Combine(_dataRoot, "Access_Instructions.txt");
                var sb = new StringBuilder();
                sb.AppendLine("NexusBI Enterprise Server - Quick Reference");
                sb.AppendLine("===========================================");
                sb.AppendLine("Primary Web URL   : http://" + hostDisplay + ":" + primaryPort);
                if (secPort > 0)
                {
                    sb.AppendLine("Standard HTTP URL : http://" + hostDisplay + (secPort == 80 ? "" : ":" + secPort));
                }
                sb.AppendLine("Windows Service   : NexusBIServer (Automatic Start at Boot)");
                sb.AppendLine("Server Tuning     : " + hw.CpuCores + " CPU Cores | " + hw.TotalRamGb + " GB RAM | DuckDB " + hw.DuckDbMemoryLimit + " (" + hw.DuckDbThreads + " threads)");
                sb.AppendLine("Data & Backups    : " + _dataDir);
                sb.AppendLine("Logs Directory    : " + _logsDir);
                sb.AppendLine("");
                sb.AppendLine("First-Time Setup:");
                sb.AppendLine("  Open the Web URL above from this server or any PC on the network.");
                sb.AppendLine("  If asked for Local Setup Token, check: " + _setupTokenFile);
                sb.AppendLine("  (This file is automatically deleted as soon as the admin account is created.)");
                File.WriteAllText(guidePath, sb.ToString(), new UTF8Encoding(false));
            }
            catch { }
        }

        private void WatchdogLoop()
        {
            int consecutiveFailures = 0;
            while (!_stopping)
            {
                Thread.Sleep(3000);
                if (_stopping || _restarting) continue;

                try
                {
                    if (File.Exists(_setupTokenFile) && !QueryNeedsInitialSetup(_localHealthBase))
                    {
                        File.Delete(_setupTokenFile);
                        LogService("Initial administrator account created; removed setup_token.txt.");
                    }
                }
                catch { }

                bool bDead = _backendProc != null && _backendProc.HasExited;
                bool gDead = _gatewayProc != null && _gatewayProc.HasExited;
                if (bDead || gDead)
                {
                    if (_stopping || _restarting) break;

                    LogService(string.Format("Detected child process exit (backendExited={0}, gatewayExited={1}).", bDead, gDead));
                    if (_serverMode)
                    {
                        consecutiveFailures++;
                        if (consecutiveFailures > 8)
                        {
                            LogService("Exceeded max consecutive child restart attempts; stopping watchdog.");
                            if (_onChildStopped != null) _onChildStopped("Services crashed repeatedly. Check logs.");
                            break;
                        }
                        Thread.Sleep(Math.Min(15000, consecutiveFailures * 3000));
                        if (_stopping) break;
                        try
                        {
                            StopChildProcessesOnly();
                            StartStackOnce(false);
                            if (_backendProc != null && !_backendProc.HasExited && _gatewayProc != null && !_gatewayProc.HasExited)
                            {
                                consecutiveFailures = 0;
                                LogService("Recovered child services cleanly.");
                            }
                        }
                        catch (Exception ex)
                        {
                            LogService("Watchdog recovery attempt failed: " + ex.Message);
                        }
                    }
                    else
                    {
                        if (_onChildStopped != null)
                        {
                            _onChildStopped("A local service stopped unexpectedly. Check logs or restart from tray icon.");
                        }
                        break;
                    }
                }
            }
        }

        public void Restart()
        {
            if (_restarting || _stopping) return;
            _restarting = true;
            try
            {
                StopChildProcessesOnly();
                StartStackOnce(true);
            }
            finally
            {
                _restarting = false;
            }
        }

        private void StopChildProcessesOnly()
        {
            if (_gatewayProc != null && !_gatewayProc.HasExited && _uiPort > 0 && !string.IsNullOrEmpty(_controlToken))
            {
                SendGracefulShutdown(string.Format("http://127.0.0.1:{0}/__gateway/shutdown", _uiPort), "X-Gateway-Token", _controlToken);
            }
            if (_backendProc != null && !_backendProc.HasExited && _backendPort > 0 && !string.IsNullOrEmpty(_controlToken))
            {
                SendGracefulShutdown(string.Format("http://127.0.0.1:{0}/_internal/shutdown", _backendPort), "X-Desktop-Control-Token", _controlToken);
            }

            TerminateProcessCleanly(_gatewayProc);
            _gatewayProc = null;
            TerminateProcessCleanly(_backendProc);
            _backendProc = null;

            if (_jobTracker != null)
            {
                _jobTracker.Dispose();
                _jobTracker = null;
            }
        }

        private static void SendGracefulShutdown(string url, string headerName, string token)
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(url);
                req.Method = "POST";
                req.Timeout = 2000;
                req.ContentLength = 0;
                req.Proxy = null;
                req.Headers[headerName] = token;
                using (var resp = (HttpWebResponse)req.GetResponse()) { }
            }
            catch { }
        }

        private static void TerminateProcessCleanly(Process proc)
        {
            if (proc == null) return;
            try
            {
                if (!proc.HasExited)
                {
                    if (!proc.WaitForExit(6000))
                    {
                        try
                        {
                            var killer = Process.Start(new ProcessStartInfo
                            {
                                FileName = "taskkill",
                                Arguments = string.Format("/PID {0} /T /F", proc.Id),
                                UseShellExecute = false,
                                CreateNoWindow = true
                            });
                            if (killer != null) killer.WaitForExit(3000);
                        }
                        catch { }
                        if (!proc.HasExited)
                        {
                            proc.Kill();
                            proc.WaitForExit(2000);
                        }
                    }
                }
            }
            catch { }
            finally
            {
                try { proc.Dispose(); } catch { }
            }
        }

        public void Stop()
        {
            if (_stopping) return;
            _stopping = true;
            LogService("Stopping NexusBI services cleanly...");
            StopChildProcessesOnly();
            try { if (File.Exists(_stateFile)) File.Delete(_stateFile); } catch { }
            if (!_serverMode)
            {
                try { if (File.Exists(_setupTokenFile)) File.Delete(_setupTokenFile); } catch { }
            }
            try { if (_gatewayLogWriter != null) _gatewayLogWriter.Dispose(); } catch { }
            try { if (_backendLogWriter != null) _backendLogWriter.Dispose(); } catch { }
            try { if (_serviceLogWriter != null) _serviceLogWriter.Dispose(); } catch { }
            _gatewayLogWriter = null;
            _backendLogWriter = null;
            _serviceLogWriter = null;
        }

        public void Dispose()
        {
            Stop();
        }
    }

    internal sealed class NexusWindowsService : ServiceBase
    {
        public const string ServiceId = "NexusBIServer";
        private readonly string _appRoot;
        private NexusRuntimeHost _host;
        private Thread _startThread;
        private volatile bool _stopRequested = false;

        public NexusWindowsService(string appRoot)
        {
            _appRoot = appRoot;
            ServiceName = ServiceId;
            CanStop = true;
            CanShutdown = true;
            AutoLog = true;
        }

        protected override void OnStart(string[] args)
        {
            _stopRequested = false;
            _startThread = new Thread(StartWorker) { IsBackground = true };
            _startThread.Start();
        }

        private void StartWorker()
        {
            try
            {
                ServerConfig cfg = ConfigStore.LoadConfig(_appRoot);
                cfg.mode = "server";
                var host = new NexusRuntimeHost(_appRoot, cfg, null, delegate(string msg)
                {
                    try { EventLog.WriteEntry(ServiceId, msg, EventLogEntryType.Error); } catch { }
                    if (!_stopRequested)
                    {
                        try { Stop(); } catch { }
                    }
                });
                _host = host;
                if (!_stopRequested)
                {
                    host.Start();
                }
            }
            catch (Exception ex)
            {
                try { EventLog.WriteEntry(ServiceId, "NexusBIServer failed to start: " + ex.ToString(), EventLogEntryType.Error); } catch { }
                if (!_stopRequested)
                {
                    ExitCode = 1;
                    try { Stop(); } catch { }
                }
            }
        }

        protected override void OnStop()
        {
            _stopRequested = true;
            RequestAdditionalTime(30000);
            if (_host != null)
            {
                _host.Stop();
                _host = null;
            }
        }

        protected override void OnShutdown()
        {
            OnStop();
            base.OnShutdown();
        }
    }

    internal sealed class SplashStatusForm : Form
    {
        private readonly Label _statusLabel;
        private readonly ProgressBar _progressBar;

        public SplashStatusForm()
        {
            Text = "NexusBI Enterprise";
            Size = new Size(460, 170);
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            BackColor = Color.FromArgb(15, 23, 42);
            ForeColor = Color.White;

            var title = new Label
            {
                Text = "NexusBI Enterprise Intelligence Platform",
                Font = new Font("Segoe UI", 12F, FontStyle.Bold),
                AutoSize = false,
                Bounds = new Rectangle(24, 20, 400, 28),
                ForeColor = Color.White
            };
            _statusLabel = new Label
            {
                Text = "Initializing analytical engine and services...",
                Font = new Font("Segoe UI", 9.5F, FontStyle.Regular),
                AutoSize = false,
                Bounds = new Rectangle(24, 56, 400, 26),
                ForeColor = Color.FromArgb(203, 213, 225)
            };
            _progressBar = new ProgressBar
            {
                Style = ProgressBarStyle.Marquee,
                MarqueeAnimationSpeed = 28,
                Bounds = new Rectangle(24, 92, 396, 16)
            };

            Controls.Add(title);
            Controls.Add(_statusLabel);
            Controls.Add(_progressBar);
        }

        public void UpdateStatus(string text)
        {
            if (IsDisposed) return;
            if (InvokeRequired)
            {
                try { BeginInvoke(new Action<string>(UpdateStatus), text); }
                catch { }
                return;
            }
            _statusLabel.Text = text;
        }
    }

    internal sealed class NexusServerManagerForm : Form
    {
        private readonly string _appRoot;
        private readonly ServerConfig _cfg;
        private readonly Label _statusBadge;
        private readonly Label _detailsLabel;
        private readonly LinkLabel _primaryLink;
        private readonly LinkLabel _secondaryLink;
        private readonly Button _startRestartBtn;
        private readonly Button _stopBtn;
        private readonly System.Windows.Forms.Timer _pollTimer;

        public NexusServerManagerForm(string appRoot)
        {
            _appRoot = appRoot;
            _cfg = ConfigStore.LoadConfig(appRoot);
            HardwareProfile hw = HardwareProfile.Detect();

            Text = "NexusBI Enterprise Server Manager";
            Size = new Size(560, 400);
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            BackColor = Color.FromArgb(15, 23, 42);
            ForeColor = Color.White;

            var header = new Label
            {
                Text = "NexusBI Enterprise — Server Control Panel",
                Font = new Font("Segoe UI", 13F, FontStyle.Bold),
                Bounds = new Rectangle(24, 18, 500, 28),
                ForeColor = Color.White
            };

            _statusBadge = new Label
            {
                Text = "Checking service status...",
                Font = new Font("Segoe UI", 10F, FontStyle.Bold),
                Bounds = new Rectangle(24, 56, 500, 26),
                ForeColor = Color.FromArgb(148, 163, 184)
            };

            string hostIp = string.IsNullOrWhiteSpace(_cfg.advertised_ip) ? NetworkHelper.DetectPrimaryLanIp() : _cfg.advertised_ip;
            int port = _cfg.web_port > 0 ? _cfg.web_port : 3000;
            string primaryUrl = string.Format("http://{0}:{1}", hostIp, port);

            var urlTitle = new Label
            {
                Text = "LAN Access URL (share with users):",
                Font = new Font("Segoe UI", 9.5F, FontStyle.Regular),
                Bounds = new Rectangle(24, 96, 500, 20),
                ForeColor = Color.FromArgb(203, 213, 225)
            };

            _primaryLink = new LinkLabel
            {
                Text = primaryUrl,
                Font = new Font("Segoe UI", 12F, FontStyle.Bold),
                LinkColor = Color.FromArgb(56, 189, 248),
                ActiveLinkColor = Color.White,
                Bounds = new Rectangle(24, 118, 500, 26)
            };
            _primaryLink.LinkClicked += delegate { ThreadPool.QueueUserWorkItem(delegate { ServerController.OpenPortal(_appRoot); }); };

            string secText = (_cfg.secondary_port > 0 && _cfg.secondary_port != port)
                ? string.Format("http://{0}{1}", hostIp, _cfg.secondary_port == 80 ? "" : ":" + _cfg.secondary_port)
                : "";
            _secondaryLink = new LinkLabel
            {
                Text = secText,
                Font = new Font("Segoe UI", 10F, FontStyle.Regular),
                LinkColor = Color.FromArgb(125, 211, 252),
                Bounds = new Rectangle(24, 146, 500, 22),
                Visible = !string.IsNullOrEmpty(secText)
            };
            _secondaryLink.LinkClicked += delegate { ThreadPool.QueueUserWorkItem(delegate { ServerController.OpenPortal(_appRoot); }); };

            _detailsLabel = new Label
            {
                Text = string.Format(
                    "Hardware Auto-Tuning: {0} CPU Cores | {1} GB RAM | DuckDB {2} ({3} threads)\r\n" +
                    "Data & Backups Folder: {4}\r\n" +
                    "Windows Service Name: {5} (Automatic Boot)",
                    hw.CpuCores, hw.TotalRamGb, hw.DuckDbMemoryLimit, hw.DuckDbThreads,
                    Path.Combine(_cfg.ResolveDataRoot(), "data"),
                    NexusWindowsService.ServiceId),
                Font = new Font("Segoe UI", 9F, FontStyle.Regular),
                Bounds = new Rectangle(24, 180, 500, 66),
                ForeColor = Color.FromArgb(203, 213, 225)
            };

            var openPortalBtn = new Button
            {
                Text = "Open Web Portal",
                Bounds = new Rectangle(24, 262, 160, 38),
                BackColor = Color.FromArgb(14, 165, 233),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat,
                Font = new Font("Segoe UI", 9.5F, FontStyle.Bold)
            };
            openPortalBtn.Click += delegate { ThreadPool.QueueUserWorkItem(delegate { ServerController.OpenPortal(_appRoot); }); };

            _startRestartBtn = new Button
            {
                Text = "Start / Restart Server",
                Bounds = new Rectangle(196, 262, 164, 38),
                BackColor = Color.FromArgb(30, 41, 59),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat
            };
            _startRestartBtn.Click += delegate { RunElevatedOrDirect("--restart-service"); };

            _stopBtn = new Button
            {
                Text = "Stop Server",
                Bounds = new Rectangle(372, 262, 152, 38),
                BackColor = Color.FromArgb(127, 29, 29),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat
            };
            _stopBtn.Click += delegate { RunElevatedOrDirect("--stop-service"); };

            var openDataBtn = new Button
            {
                Text = "Open Data & Backup Folder",
                Bounds = new Rectangle(24, 312, 242, 34),
                BackColor = Color.FromArgb(30, 41, 59),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat
            };
            openDataBtn.Click += delegate { OpenFolder(Path.Combine(_cfg.ResolveDataRoot(), "data")); };

            var openLogsBtn = new Button
            {
                Text = "Open Logs Folder",
                Bounds = new Rectangle(282, 312, 242, 34),
                BackColor = Color.FromArgb(30, 41, 59),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat
            };
            openLogsBtn.Click += delegate { OpenFolder(Path.Combine(_cfg.ResolveDataRoot(), "logs")); };

            Controls.Add(header);
            Controls.Add(_statusBadge);
            Controls.Add(urlTitle);
            Controls.Add(_primaryLink);
            Controls.Add(_secondaryLink);
            Controls.Add(_detailsLabel);
            Controls.Add(openPortalBtn);
            Controls.Add(_startRestartBtn);
            Controls.Add(_stopBtn);
            Controls.Add(openDataBtn);
            Controls.Add(openLogsBtn);

            _pollTimer = new System.Windows.Forms.Timer { Interval = 2000 };
            _pollTimer.Tick += delegate { RefreshStatus(); };
            _pollTimer.Start();
            RefreshStatus();
        }

        private void RefreshStatus()
        {
            try
            {
                ServiceControllerStatus? st = ServerController.GetServiceStatus();
                if (!st.HasValue)
                {
                    _statusBadge.Text = "Status: Service Not Installed";
                    _statusBadge.ForeColor = Color.FromArgb(248, 113, 113);
                }
                else if (st.Value == ServiceControllerStatus.Running)
                {
                    int port = _cfg.web_port > 0 ? _cfg.web_port : 3000;
                    bool apiUp = NexusRuntimeHost.HttpGetOk(string.Format("http://127.0.0.1:{0}/api/v1/health", port));
                    _statusBadge.Text = apiUp
                        ? "Status: RUNNING & HEALTHY (Ready for LAN Access)"
                        : "Status: SERVICE STARTING (Warming up BI Engine...)";
                    _statusBadge.ForeColor = apiUp
                        ? Color.FromArgb(74, 222, 128)
                        : Color.FromArgb(250, 204, 21);
                }
                else
                {
                    _statusBadge.Text = "Status: " + st.Value.ToString().ToUpperInvariant();
                    _statusBadge.ForeColor = Color.FromArgb(251, 146, 60);
                }
            }
            catch { }
        }

        private void RunElevatedOrDirect(string arg)
        {
            try
            {
                string exePath = Process.GetCurrentProcess().MainModule.FileName;
                var psi = new ProcessStartInfo
                {
                    FileName = exePath,
                    Arguments = arg,
                    UseShellExecute = true,
                    Verb = IsAdministrator() ? "" : "runas"
                };
                Process.Start(psi);
            }
            catch (Exception ex)
            {
                MessageBox.Show("Operation cancelled or failed: " + ex.Message, "NexusBI Server Manager", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        private static bool IsAdministrator()
        {
            try
            {
                var id = WindowsIdentity.GetCurrent();
                var p = new WindowsPrincipal(id);
                return p.IsInRole(WindowsBuiltInRole.Administrator);
            }
            catch
            {
                return false;
            }
        }

        private static void OpenFolder(string path)
        {
            try
            {
                Directory.CreateDirectory(path);
                Process.Start("explorer.exe", "\"" + path + "\"");
            }
            catch { }
        }
    }

    internal static class ServerController
    {
        private const string FirewallRuleName = "NexusBI Enterprise Web Server";

        public static ServiceControllerStatus? GetServiceStatus()
        {
            try
            {
                using (var sc = new ServiceController(NexusWindowsService.ServiceId))
                {
                    return sc.Status;
                }
            }
            catch
            {
                return null;
            }
        }

        private static void LogInstallOp(string appRoot, string msg)
        {
            try
            {
                ServerConfig cfg = ConfigStore.LoadConfig(appRoot);
                string logDir = Path.Combine(cfg.ResolveDataRoot(), "logs");
                Directory.CreateDirectory(logDir);
                string p = Path.Combine(logDir, "install_ops.log");
                File.AppendAllText(p, string.Format("[{0:yyyy-MM-dd HH:mm:ss}] {1}\r\n", DateTime.Now, msg), new UTF8Encoding(false));
            }
            catch { }
        }

        private static int RunHiddenProcess(string exe, string args, int timeoutMs)
        {
            var psi = new ProcessStartInfo
            {
                FileName = exe,
                Arguments = args,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            using (var p = Process.Start(psi))
            {
                p.WaitForExit(timeoutMs);
                return p.ExitCode;
            }
        }

        public static int InstallService(string appRoot)
        {
            StopService(appRoot);
            string exePath = Path.Combine(appRoot, "NexusBI.exe");
            string binPath = string.Format("\\\"{0}\\\" --service", exePath);
            int rc = 0;

            if (GetServiceStatus().HasValue)
            {
                rc = RunHiddenProcess("sc.exe", string.Format("config {0} binPath= \"{1}\" start= auto DisplayName= \"NexusBI Enterprise BI Server\"", NexusWindowsService.ServiceId, binPath), 15000);
                LogInstallOp(appRoot, "sc config rc=" + rc + " binPath=" + binPath);
            }
            else
            {
                rc = RunHiddenProcess("sc.exe", string.Format("create {0} binPath= \"{1}\" start= auto DisplayName= \"NexusBI Enterprise BI Server\"", NexusWindowsService.ServiceId, binPath), 15000);
                LogInstallOp(appRoot, "sc create rc=" + rc + " binPath=" + binPath);
                if (rc != 0) return rc;
            }

            RunHiddenProcess("sc.exe", string.Format("description {0} \"Enterprise BI, Analytics, BPMN Process Mining & DuckDB Data Warehouse Server\"", NexusWindowsService.ServiceId), 10000);
            RunHiddenProcess("sc.exe", string.Format("failure {0} reset= 86400 actions= restart/5000/restart/5000/restart/5000", NexusWindowsService.ServiceId), 10000);
            return 0;
        }

        public static int StartServiceAndWait(string appRoot, int timeoutSeconds)
        {
            ServerConfig cfg = ConfigStore.LoadConfig(appRoot);
            int port = cfg.web_port > 0 ? cfg.web_port : 3000;
            try
            {
                using (var sc = new ServiceController(NexusWindowsService.ServiceId))
                {
                    if (sc.Status == ServiceControllerStatus.Stopped || sc.Status == ServiceControllerStatus.Paused)
                    {
                        sc.Start();
                    }
                    else if (sc.Status == ServiceControllerStatus.StopPending)
                    {
                        sc.WaitForStatus(ServiceControllerStatus.Stopped, TimeSpan.FromSeconds(30));
                        sc.Start();
                    }
                    sc.WaitForStatus(ServiceControllerStatus.Running, TimeSpan.FromSeconds(100));
                }
            }
            catch (Exception ex)
            {
                LogInstallOp(appRoot, "StartServiceAndWait ServiceController exception: " + ex.Message);
                return 1;
            }

            DateTime deadline = DateTime.UtcNow.AddSeconds(timeoutSeconds);
            string healthUrl = string.Format("http://127.0.0.1:{0}/api/v1/health", port);
            while (DateTime.UtcNow < deadline)
            {
                if (NexusRuntimeHost.HttpGetOk(healthUrl))
                {
                    LogInstallOp(appRoot, "Service healthy at " + healthUrl);
                    return 0;
                }
                ServiceControllerStatus? cur = GetServiceStatus();
                if (!cur.HasValue || cur.Value == ServiceControllerStatus.Stopped)
                {
                    LogInstallOp(appRoot, "Service stopped prematurely while waiting for health at " + healthUrl);
                    return 1;
                }
                Thread.Sleep(500);
            }
            LogInstallOp(appRoot, "Timed out waiting for health at " + healthUrl);
            return 1;
        }

        public static int StopService(string appRoot)
        {
            if (!GetServiceStatus().HasValue) return 0;
            try
            {
                using (var sc = new ServiceController(NexusWindowsService.ServiceId))
                {
                    if (sc.Status != ServiceControllerStatus.Stopped && sc.Status != ServiceControllerStatus.StopPending)
                    {
                        sc.Stop();
                    }
                    sc.WaitForStatus(ServiceControllerStatus.Stopped, TimeSpan.FromSeconds(30));
                }
            }
            catch { }
            return 0;
        }

        public static int UninstallService(string appRoot)
        {
            StopService(appRoot);
            if (GetServiceStatus().HasValue)
            {
                RunHiddenProcess("sc.exe", "delete " + NexusWindowsService.ServiceId, 15000);
                Thread.Sleep(500);
            }
            return 0;
        }

        public static int ConfigureFirewall(string appRoot)
        {
            ServerConfig cfg = ConfigStore.LoadConfig(appRoot);
            if (!cfg.open_firewall) return 0;

            RemoveFirewall();
            var ports = new List<string>();
            int mainPort = cfg.web_port > 0 ? cfg.web_port : 3000;
            ports.Add(mainPort.ToString());
            if (cfg.secondary_port > 0 && cfg.secondary_port != mainPort)
            {
                ports.Add(cfg.secondary_port.ToString());
            }
            string portArg = string.Join(",", ports.ToArray());
            return RunHiddenProcess(
                "netsh.exe",
                string.Format("advfirewall firewall add rule name=\"{0}\" dir=in action=allow protocol=TCP localport={1} profile=domain,private,public enable=yes", FirewallRuleName, portArg),
                15000);
        }

        public static int RemoveFirewall()
        {
            RunHiddenProcess(
                "netsh.exe",
                string.Format("advfirewall firewall delete rule name=\"{0}\"", FirewallRuleName),
                10000);
            return 0;
        }

        public static void OpenPortal(string appRoot)
        {
            ServerConfig cfg = ConfigStore.LoadConfig(appRoot);
            int port = cfg.web_port > 0 ? cfg.web_port : 3000;
            string localHealth = string.Format("http://127.0.0.1:{0}", port);

            ServiceControllerStatus? st = GetServiceStatus();
            if (st.HasValue && st.Value != ServiceControllerStatus.Running)
            {
                StartServiceAndWait(appRoot, 45);
            }
            else if (!NexusRuntimeHost.HttpGetOk(localHealth + "/api/v1/health"))
            {
                DateTime waitEnd = DateTime.UtcNow.AddSeconds(15);
                while (DateTime.UtcNow < waitEnd)
                {
                    if (NexusRuntimeHost.HttpGetOk(localHealth + "/api/v1/health")) break;
                    Thread.Sleep(400);
                }
            }

            string hostIp = string.IsNullOrWhiteSpace(cfg.advertised_ip) ? NetworkHelper.DetectPrimaryLanIp() : cfg.advertised_ip.Trim();
            string preferredUrl = string.Format("http://{0}:{1}", hostIp, port);
            if (!NexusRuntimeHost.HttpGetOk(preferredUrl + "/api/v1/health"))
            {
                preferredUrl = localHealth;
            }

            string targetUrl = preferredUrl;
            if (NexusRuntimeHost.QueryNeedsInitialSetup(localHealth))
            {
                string tokenPath = Path.Combine(cfg.ResolveDataRoot(), "config", "setup_token.txt");
                if (File.Exists(tokenPath))
                {
                    try
                    {
                        string tok = File.ReadAllText(tokenPath, Encoding.UTF8).TrimStart('\uFEFF').Trim();
                        if (!string.IsNullOrEmpty(tok))
                        {
                            targetUrl = preferredUrl + "/?setup_token=" + Uri.EscapeDataString(tok);
                        }
                    }
                    catch { }
                }
            }
            LaunchBrowserUrl(targetUrl, false);
        }

        public static void LaunchBrowserUrl(string url, bool preferEdgeApp)
        {
            try
            {
                string[] edgePaths = new[]
                {
                    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), @"Microsoft\Edge\Application\msedge.exe"),
                    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Microsoft\Edge\Application\msedge.exe")
                };
                foreach (string edge in edgePaths)
                {
                    if (File.Exists(edge))
                    {
                        Process.Start(edge, (preferEdgeApp ? "--app=" : "") + url);
                        return;
                    }
                }
                string[] chromePaths = new[]
                {
                    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Google\Chrome\Application\chrome.exe"),
                    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), @"Google\Chrome\Application\chrome.exe")
                };
                foreach (string chrome in chromePaths)
                {
                    if (File.Exists(chrome))
                    {
                        Process.Start(chrome, (preferEdgeApp ? "--app=" : "") + url);
                        return;
                    }
                }
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            }
            catch { }
        }
    }

    internal sealed class NexusApplicationContext : ApplicationContext
    {
        public const string MutexName = @"Local\NexusBI_Desktop_Instance";
        private const string StopEventName = @"Local\NexusBI_Stop_Signal";

        private readonly string _appRoot;
        private readonly ServerConfig _cfg;
        private readonly SynchronizationContext _uiSync;
        private NotifyIcon _trayIcon;
        private SplashStatusForm _splash;
        private NexusRuntimeHost _host;
        private EventWaitHandle _stopEvent;
        private Thread _stopListenerThread;
        private volatile bool _exiting = false;
        private volatile bool _restarting = false;

        public NexusApplicationContext(string appRoot, ServerConfig cfg)
        {
            _appRoot = appRoot;
            _cfg = cfg;
            SetupTray();

            bool createdNew;
            _stopEvent = new EventWaitHandle(false, EventResetMode.ManualReset, StopEventName, out createdNew);
            if (!createdNew) _stopEvent.Reset();

            _stopListenerThread = new Thread(ListenForStopSignal) { IsBackground = true };
            _stopListenerThread.Start();

            _splash = new SplashStatusForm();
            _splash.Show();
            _uiSync = SynchronizationContext.Current ?? new WindowsFormsSynchronizationContext();

            ThreadPool.QueueUserWorkItem(delegate { StartAllAndLaunch(); });
        }

        private void SetupTray()
        {
            var menu = new ContextMenuStrip();
            menu.Items.Add("Open NexusBI in Browser", null, delegate { OpenBrowser(false); });
            menu.Items.Add("Open NexusBI App Window", null, delegate { OpenBrowser(true); });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Restart Local Services", null, delegate { RestartServicesAsync(); });
            menu.Items.Add("Open Data Folder", null, delegate { OpenFolder(Path.Combine(_cfg.ResolveDataRoot(), "data")); });
            menu.Items.Add("Open Logs Folder", null, delegate { OpenFolder(Path.Combine(_cfg.ResolveDataRoot(), "logs")); });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Exit & Stop Services", null, delegate { ShutdownAndExit(); });

            Icon appIcon = SystemIcons.Application;
            try
            {
                string exePath = Process.GetCurrentProcess().MainModule.FileName;
                Icon extracted = Icon.ExtractAssociatedIcon(exePath);
                if (extracted != null) appIcon = extracted;
            }
            catch { }

            _trayIcon = new NotifyIcon
            {
                Icon = appIcon,
                Text = "NexusBI Enterprise",
                ContextMenuStrip = menu,
                Visible = true
            };
            _trayIcon.DoubleClick += delegate { OpenBrowser(false); };
        }

        private void StartAllAndLaunch()
        {
            try
            {
                _host = new NexusRuntimeHost(
                    _appRoot,
                    _cfg,
                    delegate(string status) { _splash.UpdateStatus(status); },
                    delegate(string msg)
                    {
                        if (!_exiting && !_restarting && _trayIcon != null)
                        {
                            _trayIcon.ShowBalloonTip(4000, "NexusBI Service Stopped", msg, ToolTipIcon.Warning);
                        }
                    });
                _host.Start();

                string targetUrl = _host.PublicUrl;
                if (NexusRuntimeHost.QueryNeedsInitialSetup(_host.LocalHealthBase) && !string.IsNullOrEmpty(_host.EphemeralSetupToken))
                {
                    targetUrl = _host.PublicUrl + "/?setup_token=" + Uri.EscapeDataString(_host.EphemeralSetupToken);
                }

                HideSplash();
                _trayIcon.ShowBalloonTip(3000, "NexusBI Ready", "NexusBI is running locally on " + _host.PublicUrl, ToolTipIcon.Info);
                ServerController.LaunchBrowserUrl(targetUrl, false);
            }
            catch (Exception ex)
            {
                ShowStartupFailure("Failed to start NexusBI: " + ex.Message);
            }
        }

        private void HideSplash()
        {
            if (_splash == null || _splash.IsDisposed) return;
            try { _splash.BeginInvoke(new Action(delegate { _splash.Hide(); })); } catch { }
        }

        private void ShowStartupFailure(string message)
        {
            HideSplash();
            string logsDir = Path.Combine(_cfg.ResolveDataRoot(), "logs");
            string logTail = ReadLogTail(logsDir, "backend.log", 20) + "\n" + ReadLogTail(logsDir, "frontend.log", 12);
            string full = message + "\n\nLogs location: " + logsDir + "\n\n" + logTail;
            DialogResult res = MessageBox.Show(
                full + "\n\nClick Retry to attempt restart, or Cancel to open the Logs folder and exit.",
                "NexusBI Startup Error",
                MessageBoxButtons.RetryCancel,
                MessageBoxIcon.Error);
            if (res == DialogResult.Retry)
            {
                RestartServicesAsync();
            }
            else
            {
                OpenFolder(logsDir);
                ShutdownAndExit();
            }
        }

        private static string ReadLogTail(string logsDir, string name, int maxLines)
        {
            try
            {
                string p = Path.Combine(logsDir, name);
                if (!File.Exists(p)) return "";
                string[] lines = File.ReadAllLines(p);
                int start = Math.Max(0, lines.Length - maxLines);
                var sb = new StringBuilder();
                sb.AppendLine("--- " + name + " ---");
                for (int i = start; i < lines.Length; i++) sb.AppendLine(lines[i]);
                return sb.ToString();
            }
            catch { return ""; }
        }

        private void OpenBrowser(bool preferEdgeApp)
        {
            if (_host == null || string.IsNullOrEmpty(_host.PublicUrl)) return;
            string url = _host.PublicUrl;
            if (NexusRuntimeHost.QueryNeedsInitialSetup(_host.LocalHealthBase) && !string.IsNullOrEmpty(_host.EphemeralSetupToken))
            {
                url = _host.PublicUrl + "/?setup_token=" + Uri.EscapeDataString(_host.EphemeralSetupToken);
            }
            ServerController.LaunchBrowserUrl(url, preferEdgeApp);
        }

        private static void OpenFolder(string path)
        {
            try
            {
                Directory.CreateDirectory(path);
                Process.Start("explorer.exe", "\"" + path + "\"");
            }
            catch { }
        }

        private void RestartServicesAsync()
        {
            if (_restarting) return;
            _restarting = true;
            ThreadPool.QueueUserWorkItem(delegate
            {
                try
                {
                    if (_splash != null && !_splash.IsDisposed)
                    {
                        try { _splash.BeginInvoke(new Action(delegate { _splash.Show(); })); } catch { }
                    }
                    if (_host != null) _host.Restart();
                    HideSplash();
                }
                catch (Exception ex)
                {
                    ShowStartupFailure("Restart failed: " + ex.Message);
                }
                finally
                {
                    _restarting = false;
                }
            });
        }

        private void ListenForStopSignal()
        {
            try
            {
                _stopEvent.WaitOne();
                if (!_exiting) ShutdownAndExit();
            }
            catch { }
        }

        private void ShutdownAndExit()
        {
            if (_exiting) return;
            _exiting = true;
            if (_host != null)
            {
                _host.Stop();
                _host = null;
            }
            _uiSync.Post(delegate
            {
                if (_trayIcon != null)
                {
                    _trayIcon.Visible = false;
                    _trayIcon.Dispose();
                }
                if (_splash != null && !_splash.IsDisposed)
                {
                    try { _splash.Close(); } catch { }
                }
                try { ExitThread(); } catch { Application.Exit(); }
            }, null);
        }

        public static int StopRunningDesktopInstance()
        {
            try
            {
                EventWaitHandle ev = EventWaitHandle.OpenExisting(StopEventName);
                ev.Set();
                ev.Dispose();
            }
            catch (WaitHandleCannotBeOpenedException)
            {
                return 0;
            }

            DateTime deadline = DateTime.UtcNow.AddSeconds(12);
            while (DateTime.UtcNow < deadline)
            {
                bool free;
                using (var m = new Mutex(false, MutexName, out free))
                {
                    if (free) return 0;
                }
                Thread.Sleep(300);
            }
            return 0;
        }
    }

    internal static class Program
    {
        private static string GetArgValue(string[] args, string key, string fallback)
        {
            for (int i = 0; i < args.Length - 1; i++)
            {
                if (string.Equals(args[i], key, StringComparison.OrdinalIgnoreCase))
                {
                    return args[i + 1];
                }
            }
            return fallback;
        }

        private static int ParseInt(string raw, int fallback)
        {
            int val;
            if (int.TryParse(raw, out val)) return val;
            return fallback;
        }

        private static void FocusExistingDesktopInstance(ServerConfig cfg)
        {
            try
            {
                string stateFile = Path.Combine(cfg.ResolveDataRoot(), "runtime", "state.json");
                if (File.Exists(stateFile))
                {
                    string json = File.ReadAllText(stateFile, Encoding.UTF8);
                    int idx = json.IndexOf("\"ui_url\":\"", StringComparison.Ordinal);
                    if (idx >= 0)
                    {
                        int start = idx + 10;
                        int end = json.IndexOf("\"", start, StringComparison.Ordinal);
                        if (end > start)
                        {
                            string url = json.Substring(start, end - start);
                            ServerController.LaunchBrowserUrl(url, false);
                            return;
                        }
                    }
                }
            }
            catch { }
            MessageBox.Show("NexusBI is already running in the system tray.", "NexusBI Enterprise", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        [STAThread]
        private static int Main(string[] args)
        {
            if (!Environment.Is64BitOperatingSystem)
            {
                MessageBox.Show(
                    "NexusBI Enterprise requires a 64-bit (x64) edition of Windows 10, Windows 11, or Windows Server 2019/2022.",
                    "Unsupported Windows Architecture",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                return 1;
            }

            string appRoot = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory);
            string cmd = (args.Length > 0) ? args[0].Trim().ToLowerInvariant() : "";

            if (cmd == "--detect-ip")
            {
                string detected = NetworkHelper.DetectPrimaryLanIp();
                if (args.Length > 1 && !string.IsNullOrWhiteSpace(args[1]))
                {
                    File.WriteAllText(args[1], detected, new UTF8Encoding(false));
                }
                else
                {
                    Console.WriteLine(detected);
                }
                return 0;
            }

            if (cmd == "--configure")
            {
                var cfgNew = new ServerConfig();
                cfgNew.mode = GetArgValue(args, "--mode", "server");
                cfgNew.data_root = GetArgValue(args, "--data-root", "");
                cfgNew.web_port = ParseInt(GetArgValue(args, "--port", "3000"), 3000);
                cfgNew.secondary_port = ParseInt(GetArgValue(args, "--secondary-port", "80"), 80);
                cfgNew.advertised_ip = GetArgValue(args, "--server-ip", NetworkHelper.DetectPrimaryLanIp());
                cfgNew.listen_host = cfgNew.IsServerMode() ? "0.0.0.0" : "127.0.0.1";
                cfgNew.open_firewall = GetArgValue(args, "--firewall", "1") == "1";
                ConfigStore.SaveConfig(appRoot, cfgNew);
                return 0;
            }

            if (cmd == "--service")
            {
                ServiceBase.Run(new NexusWindowsService(appRoot));
                return 0;
            }
            if (cmd == "--install-service")
            {
                return ServerController.InstallService(appRoot);
            }
            if (cmd == "--start-service")
            {
                return ServerController.StartServiceAndWait(appRoot, 120);
            }
            if (cmd == "--restart-service")
            {
                ServerController.StopService(appRoot);
                return ServerController.StartServiceAndWait(appRoot, 120);
            }
            if (cmd == "--stop-service")
            {
                return ServerController.StopService(appRoot);
            }
            if (cmd == "--uninstall-service")
            {
                return ServerController.UninstallService(appRoot);
            }
            if (cmd == "--configure-firewall")
            {
                return ServerController.ConfigureFirewall(appRoot);
            }
            if (cmd == "--remove-firewall")
            {
                return ServerController.RemoveFirewall();
            }
            if (cmd == "--open-portal")
            {
                ServerController.OpenPortal(appRoot);
                return 0;
            }
            if (cmd == "--manager")
            {
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new NexusServerManagerForm(appRoot));
                return 0;
            }
            if (cmd == "--stop")
            {
                NexusApplicationContext.StopRunningDesktopInstance();
                ServerController.StopService(appRoot);
                return 0;
            }

            ServerConfig cfg = ConfigStore.LoadConfig(appRoot);
            if (cfg.IsServerMode())
            {
                ServerController.OpenPortal(appRoot);
                return 0;
            }

            bool createdNew;
            using (var mutex = new Mutex(true, NexusApplicationContext.MutexName, out createdNew))
            {
                if (!createdNew)
                {
                    FocusExistingDesktopInstance(cfg);
                    return 0;
                }

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                var ctx = new NexusApplicationContext(appRoot, cfg);
                Application.Run(ctx);
                return 0;
            }
        }
    }
}
