"""Pedidos de alvará publicados no Diário Oficial da Cidade de São Paulo (edição diária em JSON, "Diário Aberto").
A Prefeitura publica todo dia os despachos do licenciamento (Aprova Digital): comunique-se, deferimentos e
indeferimentos de alvarás de edificação nova, reforma e demolição. O pedido aparece aqui semanas antes de o alvará
entrar no relatório mensal de alvarás emitidos.
Guarda só o número do processo, o assunto, a data e o tipo do despacho. O interessado só é guardado quando é uma
empresa (pessoas físicas são descartadas)."""
import html, json, os, re, time, urllib.request
from datetime import date, timedelta

URL = "https://diariooficial.prefeitura.sp.gov.br/md_epubli_controlador.php?acao=edicao_download&dta={}&formato=json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"}
PROC = re.compile(r"processo de n[úu]mero\s+(\d{1,7}-\d{2}-SP-[A-Z]{3})\s+e assunto\s+(.+?)(?:\s+cujo|\s+foi\b|\s*\.\s|$)", re.I)
SEI = re.compile(r"Processo SEI:?\s*([\d.]+/\d{7}-\d)")
INTER = re.compile(r"Interessad[oa]s?:?\s*(.+?)\s*(?:\.\s*O processo|\.?\s*COMUNIQUE|\.?\s*DESPACHO|\.?\s*O pedido|$)", re.I)
RELEV = re.compile(r"Edifica[çc][ãa]o Nova|Reforma|Demoli", re.I)
SO_HIS = re.compile(r"\(\s*HIS", re.I)
PJ = re.compile(r"\b(LTDA|S\.?\s?A\.?|S/A|EIRELI|EMPREENDIMENTOS?|INCORPORA\w*|ENGENHARIA|CONSTRU\w*|PARTICIPA\w*|HOLDING|SPE|IMOBILI\w*|"
                r"ADMINISTRA\w*|INVESTIMENTOS?|PATRIMONI\w*|COM[EÉ]RCIO|HOTE(L|IS)|HOSPITA\w*|BANCO|IGREJA|ASSOCIA\w*|FUNDA[CÇ]\w*|"
                r"COL[EÉ]GIO|ESCOLA|CONDOM[IÍ]NIO|INSTITUTO|SOCIEDADE|COMPANHIA|CIA|ME|EPP|LOJAS?|SUPERMERCADOS?|SHOPPING)\b", re.I)

def limpa(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(s or "")))).strip()

def edicao(d):
    u = URL.format(d.strftime("%d/%m/%Y"))
    for t in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=120) as r:
                b = r.read()
            txt = b.decode("utf-8", "replace").strip().rstrip(";").strip()
            if not txt.startswith("{"): return []          # sem edição nesse dia (fim de semana, feriado) ou ainda não publicada
            j = json.loads(txt).get("edicao") or []
            return list(j.values()) if isinstance(j, dict) else j
        except urllib.error.HTTPError as e:
            if e.code in (403, 429): raise
        except Exception as e:
            if t == 2: print("diário", d, str(e)[:100])
        time.sleep(4)
    return []

def tipo(assunto):
    a = assunto.lower()
    if "demoli" in a and "edifica" not in a: return "DEMOLIÇÃO"
    if "reforma" in a: return "REFORMA"
    return "EDIFICAÇÃO NOVA"

def etapa(serie, assunto):
    s, a = serie.lower(), assunto.lower()
    if "indeferid" in s: return "INDEFERIDO"
    if "deferid" in s:
        if "demoli" in a and "edifica" not in a: return "DEMOLIÇÃO AUTORIZADA"
        if "execu" in a: return "EXECUÇÃO LIBERADA"
        return "PROJETO APROVADO"
    return "PEDIDO EM ANÁLISE"

def interessado(txt):
    m = INTER.search(txt)
    if not m: return None
    n = m.group(1).strip(" .;,")
    return n[:90] if PJ.search(n) else None            # pessoa física: não guarda

def coleta(arq, dias_inicio=45, max_dias=12, guarda_dias=150):
    """Lê as edições desde a última data processada (no máximo max_dias por execução) e devolve o histórico por processo."""
    st = json.load(open(arq)) if os.path.exists(arq) else {"ultima": None, "proc": {}}
    hoje = date.today()
    ini = date.fromisoformat(st["ultima"]) + timedelta(days=1) if st.get("ultima") else hoje - timedelta(days=dias_inicio)
    lidas = novos = 0
    d = ini
    while d <= hoje and lidas < max_dias:
        if d.weekday() < 6:                               # o Diário sai de terça a sábado; segunda costuma vir vazia
            L = edicao(d); lidas += 1
            if not L and d >= hoje - timedelta(days=1): break      # edição de hoje/ontem ainda não publicada: tenta de novo amanhã
            for x in L:
                txt = limpa(x.get("conteudo"))
                m = PROC.search(txt)
                if not m: continue
                proc, ass = m.group(1).upper(), m.group(2).strip(" .")
                if not proc.endswith("-ALV") or not RELEV.search(ass): continue
                if SO_HIS.search(ass) and "exceto" not in ass.lower(): continue
                r = st["proc"].setdefault(proc, {"processo": proc, "eventos": []})
                if not r.get("sei"):
                    s = SEI.search(txt) or SEI.search(str(x.get("processo") or ""))
                    if s: r["sei"] = s.group(1)
                emp = interessado(txt)
                if emp: r["requerente"] = emp
                ev = [d.isoformat(), str(x.get("serie") or "").strip(), ass[:140], str(x.get("link") or "")[:300]]
                if not any(e[0] == ev[0] and e[1] == ev[1] for e in r["eventos"]):
                    r["eventos"].append(ev); novos += 1
            time.sleep(1)
        st["ultima"] = d.isoformat()
        d += timedelta(days=1)
    lim = (hoje - timedelta(days=guarda_dias)).isoformat()
    st["proc"] = {k: v for k, v in st["proc"].items() if max(e[0] for e in v["eventos"]) >= lim}
    for v in st["proc"].values():
        v["eventos"].sort()
        ult = v["eventos"][-1]
        v["tipo"], v["etapa"], v["data"], v["primeira"] = tipo(ult[2]), etapa(ult[1], ult[2]), ult[0], v["eventos"][0][0]
    json.dump(st, open(arq, "w"), ensure_ascii=False, separators=(",", ":"))
    print(f"Diário Oficial: {lidas} edições lidas até {st['ultima']}, {novos} despachos novos, {len(st['proc'])} processos acompanhados")
    return st["proc"]
