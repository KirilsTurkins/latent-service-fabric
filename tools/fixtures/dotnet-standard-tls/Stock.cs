using System;
using System.Security.Cryptography.X509Certificates;
using StandardNetworking;

using var root = X509CertificateLoader.LoadCertificateFromFile(args[4]);
Console.WriteLine(SecureExchange.Run(args[0], args[1], args[2], int.Parse(args[3]), root));
