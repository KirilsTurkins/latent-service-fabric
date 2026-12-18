using System;
using System.Security.Cryptography.X509Certificates;
using OrdinaryMail;

using var root = X509CertificateLoader.LoadCertificateFromFile(args[4]);
Console.WriteLine(SecureDelivery.Send(args[0], args[1], args[2], int.Parse(args[3]), root));
