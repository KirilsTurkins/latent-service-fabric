using System.Globalization;
using System.Text;
using Force.Crc32;
using ServiceWorld;
namespace ServiceWorld.wit.Exports.examples.greeting;
public class ApiExportsImpl : IApiExports
{
    public static Result<string, string> Greet(string name)
    {
        if (name.Length == 0) return Result<string, string>.Err("Provide nonempty input.");
        uint value = Crc32Algorithm.Compute(Encoding.UTF8.GetBytes(name));
        return Result<string, string>.Ok(value.ToString("x8", CultureInfo.InvariantCulture));
    }
}
