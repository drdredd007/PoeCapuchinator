using System.Security.Cryptography;
using System.Text.Json;
using LibGGPK3;
using LibGGPK3.Records;

if (args.Length != 3 || !(args[0] is "extract" or "replace")) {
    Console.Error.WriteLine("Pack extract|replace <Content.ggpk> <directory>"); return 2;
}
try {
    var write = args[0] == "replace";
    var root = Path.GetFullPath(args[2]);
    using var stream = File.Open(args[1], FileMode.Open,write ? FileAccess.ReadWrite : FileAccess.Read, FileShare.Read);
    using var pack = new GGPK(stream);
    if (!pack.Root.TryFindNode("Bundles2",out var node) || node is not DirectoryRecord bundles)
        throw new InvalidDataException("Archive contains no Bundles2 directory.");
    if (!write) {
        if (Directory.Exists(root)) throw new IOException("Extraction requires a new folder.");
        Extract(bundles,root);
    } else {
        using var state=JsonDocument.Parse(File.ReadAllText(Path.Combine(root,".poe2-view-prototype","state.json")));
        var original=state.RootElement.GetProperty("original_hashes");
        var selected=state.RootElement.GetProperty("hashes");
        var writes=new List<(FileRecord record,string local,string hash)>();
        foreach (var item in selected.EnumerateObject()) {
            var name=item.Name;
            if (name.Split('/').Any(InvalidName)) throw new InvalidDataException("Invalid path in profile.");
            var hash=item.Value.GetString()!;
            var expected=original.GetProperty(name).GetString()!;
            var local=Path.Combine(root,name);
            if (!bundles.TryFindNode(name,out var child) || child is not FileRecord file)
                throw new InvalidDataException("Resource missing: " + name);
            if (!SameHash(file.Read(),expected) || !SameHash(File.ReadAllBytes(local),hash))
                throw new InvalidDataException("Resource version mismatch: " + name);
            if (hash!=expected) writes.Add((file,local,hash));
        }
        foreach (var (file,local,hash) in writes) {
            file.Write(File.ReadAllBytes(local));
            if (!SameHash(file.Read(),hash)) throw new IOException("Written resource failed verification: " + local);
        }
        pack.Flush();
        Console.WriteLine($"Bundles written: {writes.Count}");
    }
    return 0;
} catch(Exception e) {Console.Error.WriteLine(e.Message);return 1;}

static bool InvalidName(string name) =>
    String.IsNullOrEmpty(name) || name is "." or ".." || name.IndexOfAny(Path.GetInvalidFileNameChars())>=0 ||
    name.Contains('/') || name.Contains('\\') || name.Contains(':');

static bool SameHash(byte[] bytes,string expected) =>
    Convert.ToHexString(SHA256.HashData(bytes)).Equals(expected,StringComparison.OrdinalIgnoreCase);

static void Extract(DirectoryRecord dir,string target) {
    Directory.CreateDirectory(target);
    foreach(var node in dir) {
        if (InvalidName(node.Name)) throw new InvalidDataException("Invalid name in archive.");
        var path=Path.Combine(target,node.Name);
        if (node is DirectoryRecord sub) Extract(sub,path);
        if (node is FileRecord file) {
            using var output=new FileStream(path,FileMode.CreateNew);
            output.Write(file.Read());
        }
    }
}
