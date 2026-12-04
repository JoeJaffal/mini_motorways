using System;
using System.IO;
using System.Linq;
using System.Text.Json;
using MotorwaysSim;

internal static class BrowserReplay
{
    public static void Export(string path, JsonSerializerOptions json)
    {
        if (!string.Equals(Path.GetExtension(path), ".json", StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Choose the .json recording produced by Part 1.");
        var recording = JsonSerializer.Deserialize<AiReplayRecording>(File.ReadAllText(path), json);
        var session = new AiReplaySession(recording);
        var world = session.World;
        string destination = Path.GetFullPath(Path.ChangeExtension(path, ".html"));
        string temporary = destination + "." + Guid.NewGuid().ToString("N") + ".tmp";
        using var template = new StreamReader(typeof(BrowserReplay).Assembly.GetManifestResourceStream("BrowserReplay.html"));
        string[] parts = template.ReadToEnd().Split("<!-- REPLAY DATA -->");
        const int width = TrafficWorld.Width, height = TrafficWorld.Height;
        var terrain = new byte[width * height];
        for (int i = 0; i < terrain.Length; i++)
        {
            int x = i % width, y = i / width;
            terrain[i] = (byte)(world.Water[x,y] ? 1 : world.Blocked[x,y] ? 2 : world.Rails[x,y] ? 3 : 0);
        }
        try
        {
            using (var writer = new StreamWriter(temporary))
            {
                writer.Write(parts[0]);
                writer.Write(JsonSerializer.Serialize(new {recording.seed, recording.scenario, recording.score, width, height, terrain}, json));
                writer.Write(",frames=[");
                while (true)
                {
                    var roads = new byte[width * height];
                    for (int i = 0; i < roads.Length; i++) roads[i] = (byte)world.Connections[i % width,i / width];
                    var frame = new {
                        time = Math.Round(world.Time, 2), trips = world.TripsCompleted, roads,
                        buildings = world.Buildings.Select(b => new[]{b.Cell.X,b.Cell.Y,b.Color,b.IsHouse ? 1 : 0,b.Demand,b.Id}),
                        cars = world.Cars.Where(v => v.Stage != TripStage.Home).Select(v =>
                            new[]{Math.Round(v.Position.X,2),Math.Round(v.Position.Y,2),(double)v.Color}),
                        motorways = world.Motorways.Select(m => new[]{m.Start.X,m.Start.Y,m.End.X,m.End.Y})
                    };
                    writer.Write(JsonSerializer.Serialize(frame, json));
                    if (session.Complete) break;
                    writer.Write(',');
                    int command = session.CompletedCommands;
                    while (session.CompletedCommands == command) session.AdvanceTick();
                }
                writer.Write(']');
                writer.Write(parts[1]);
            }
            File.Move(temporary, destination, true);
            Console.WriteLine($"Verified {session.CompletedCommands} commands, {world.TripsCompleted} trips. Open {destination}");
        }
        finally { File.Delete(temporary); }
    }
}
