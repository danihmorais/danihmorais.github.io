using System;
using System.IO;
using System.Text;

class TestEdgeLogin {
    static string Area(string json) {
        using (var data = new MemoryStream(Encoding.UTF8.GetBytes(json)))
            return PublicadorEdge.AuthenticatedArea(data);
    }

    static void Main() {
        const string expected = "https://portal.ecrie.com.br/Sistema/Autenticado/";
        var area = Area(@"[
            {""type"":""page"",""url"":""https://ecrie.com.br/Sistema/Default.aspx""},
            {""type"":""page"",""url"":""https://portal.ecrie.com.br/sistema/autenticado/Inicio.aspx?id=private#test""}
        ]");
        if (area != expected) throw new Exception("Unexpected authenticated area");
        if (Area(@"[
            {""type"":""iframe"",""url"":""https://ecrie.com.br/Sistema/Autenticado/""},
            {""type"":""page"",""url"":""https://ecrie.com.br/Sistema/Default.aspx?next=/Sistema/Autenticado/""},
            {""type"":""page"",""url"":""https://ecrie.com.br.other.test/Sistema/Autenticado/""},
            {""type"":""page"",""url"":""http://ecrie.com.br/Sistema/Autenticado/""},
            {""type"":""page"",""url"":""https://ecrie.com.br:8000/Sistema/Autenticado/""},
            {""type"":""page"",""url"":""https://user@ecrie.com.br/Sistema/Autenticado/""},
            {""type"":""page"",""url"":""https://ecrie.com.br/Sistema/AutenticadoFake/""}
        ]") != null) throw new Exception("Unexpected access");
        string previous = null;
        if (PublicadorEdge.Confirmed(null, ref previous) ||
            PublicadorEdge.Confirmed(area, ref previous) ||
            PublicadorEdge.Confirmed(null, ref previous) ||
            PublicadorEdge.Confirmed(area, ref previous) ||
            !PublicadorEdge.Confirmed(area, ref previous))
            throw new Exception("Expected two consecutive observations");
        Console.WriteLine("Edge login checks passed");
    }
}
