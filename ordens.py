"""General Orders (desafios diarios), moedas e loja do General Action.

Sem pygame. O progresso fica num arquivo JSON ao lado do jogo (general_orders.json).
ATENCAO: como o arquivo fica no PC do jogador, ele pode ser editado. Por isso os itens
de vantagem sao pequenos e baratos de equilibrar; nao use isto para nada competitivo serio.
"""
import datetime
import json
import os
import random

# slot: nick / bala / aura (so um de cada equipado). tipo "perk" vale sempre que for comprado.
ITENS = [
    {"id": "nick_ouro", "nome": "Gold Nickname", "preco": 150, "tipo": "cos", "slot": "nick", "valor": 1,
     "desc": "Your name shows in gold."},
    {"id": "bala_vermelha", "nome": "Red Tracers", "preco": 200, "tipo": "cos", "slot": "bala", "valor": 1,
     "desc": "Your bullets are red."},
    {"id": "bala_verde", "nome": "Green Tracers", "preco": 200, "tipo": "cos", "slot": "bala", "valor": 2,
     "desc": "Your bullets are green."},
    {"id": "bala_roxa", "nome": "Purple Tracers", "preco": 250, "tipo": "cos", "slot": "bala", "valor": 3,
     "desc": "Your bullets are purple."},
    {"id": "aura_ouro", "nome": "Gold Aura", "preco": 300, "tipo": "cos", "slot": "aura", "valor": 1,
     "desc": "A golden ring around you."},
    {"id": "pente_extra", "nome": "Extra Magazine", "preco": 400, "tipo": "perk", "efeito": "municao",
     "valor": 4, "desc": "+4 ammo per magazine."},
    {"id": "recarga_rapida", "nome": "Quick Reload", "preco": 400, "tipo": "perk", "efeito": "recarga",
     "valor": 0.8, "desc": "Reload 0.8s faster."},
    {"id": "tenis", "nome": "Running Shoes", "preco": 500, "tipo": "perk", "efeito": "velocidade",
     "valor": 0.08, "desc": "Move 8% faster."},
    {"id": "colete", "nome": "Vest", "preco": 600, "tipo": "perk", "efeito": "vida",
     "valor": 20, "desc": "+20 max HP."},
]
ITENS_POR_ID = {i["id"]: i for i in ITENS}

# (tipo de evento, texto, meta, recompensa em moedas)
MODELOS = [
    ("kills", "Eliminate {n} enemies", 8, 60),
    ("kills", "Eliminate {n} enemies", 15, 120),
    ("partidas", "Finish {n} matches", 2, 50),
    ("vitorias", "Win {n} match", 1, 80),
    ("capturas", "Score {n} points in Team Point", 2, 70),
    ("gols", "Score {n} goals in General Soccer", 2, 70),
    ("escada", "Climb ladders {n} times", 5, 50),
]
QTD_DESAFIOS = 3


def _padrao():
    return {"moedas": 0, "dia": "", "desafios": [], "itens": [],
            "equipados": {"nick": 0, "bala": 0, "aura": 0}}


def limpar_dados(d):
    """Valida um progresso vindo do arquivo ou da rede. Qualquer coisa estranha vira o padrao."""
    try:
        novo = _padrao()
        novo["moedas"] = max(0, min(10 ** 7, int(d.get("moedas", 0))))
        novo["dia"] = str(d.get("dia", ""))[:10]
        novo["itens"] = list(dict.fromkeys(i for i in d.get("itens", []) if i in ITENS_POR_ID))
        eq = d.get("equipados", {})
        for slot in ("nick", "bala", "aura"):
            novo["equipados"][slot] = max(0, min(9, int(eq.get(slot, 0))))
        novo["desafios"] = [
            {"tipo": str(c["tipo"])[:20], "texto": str(c["texto"])[:80], "meta": max(1, int(c["meta"])),
             "rec": int(c["rec"]), "progresso": int(c.get("progresso", 0)),
             "feito": bool(c.get("feito", False))}
            for c in d.get("desafios", [])[:QTD_DESAFIOS]
        ]
        return novo
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return _padrao()


class Progresso:
    def __init__(self, caminho, hoje_fn=None):
        self.caminho = caminho
        self.hoje_fn = hoje_fn or datetime.date.today
        self.dados = _padrao()
        self.ao_salvar = None
        self.carregar()
        self.verificar_dia()

    # ---------------- arquivo ----------------
    def carregar(self):
        try:
            if os.path.exists(self.caminho):
                with open(self.caminho, "r", encoding="utf-8") as f:
                    self.dados = limpar_dados(json.load(f))
        except (OSError, ValueError):
            self.dados = _padrao()      # arquivo corrompido: recomeca

    def substituir(self, dados):
        """Troca o progresso inteiro (ex.: veio da conta online), sem marcar como alteracao local."""
        gancho, self.ao_salvar = self.ao_salvar, None
        self.dados = limpar_dados(dados)
        if not self.verificar_dia():
            self.salvar()
        self.ao_salvar = gancho

    def salvar(self):
        try:
            tmp = self.caminho + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.dados, f, indent=1)
            os.replace(tmp, self.caminho)
        except OSError as e:
            print("Erro ao salvar General Orders:", e)
        if self.ao_salvar:
            self.ao_salvar()

    # ---------------- desafios ----------------
    def _hoje(self):
        return self.hoje_fn()

    def verificar_dia(self):
        """Se mudou o dia, sorteia novos desafios. Devolve True se renovou."""
        hoje = self._hoje()
        if self.dados["dia"] == hoje.isoformat() and self.dados["desafios"]:
            return False
        rng = random.Random(hoje.toordinal())
        modelos = MODELOS[:]
        rng.shuffle(modelos)
        escolhidos, tipos = [], set()
        for tipo, texto, meta, rec in modelos:
            if tipo in tipos:
                continue
            tipos.add(tipo)
            escolhidos.append({"tipo": tipo, "texto": texto.format(n=meta), "meta": meta,
                               "rec": rec, "progresso": 0, "feito": False})
            if len(escolhidos) == QTD_DESAFIOS:
                break
        self.dados["dia"] = hoje.isoformat()
        self.dados["desafios"] = escolhidos
        self.salvar()
        return True

    def registrar(self, tipo, n=1):
        """Soma progresso. Devolve a lista de desafios concluidos agora (moedas ja creditadas)."""
        concluidos = []
        mudou = False
        for c in self.dados["desafios"]:
            if c["tipo"] != tipo or c["feito"]:
                continue
            c["progresso"] = min(c["meta"], c["progresso"] + int(n))
            mudou = True
            if c["progresso"] >= c["meta"]:
                c["feito"] = True
                self.dados["moedas"] += c["rec"]
                concluidos.append(c)
        if mudou:
            self.salvar()
        return concluidos

    def segundos_ate_novo_dia(self):
        agora = datetime.datetime.now()
        amanha = datetime.datetime.combine(agora.date() + datetime.timedelta(days=1), datetime.time.min)
        return max(0, int((amanha - agora).total_seconds()))

    # ---------------- loja ----------------
    @property
    def moedas(self):
        return self.dados["moedas"]

    def possui(self, item_id):
        return item_id in self.dados["itens"]

    def equipado(self, item_id):
        item = ITENS_POR_ID[item_id]
        return item["tipo"] == "cos" and self.dados["equipados"][item["slot"]] == item["valor"] and self.possui(item_id)

    def comprar(self, item_id):
        item = ITENS_POR_ID.get(item_id)
        if item is None:
            return False, "Unknown item."
        if self.possui(item_id):
            return False, "You already own this."
        if self.dados["moedas"] < item["preco"]:
            return False, "Not enough coins."
        self.dados["moedas"] -= item["preco"]
        self.dados["itens"].append(item_id)
        if item["tipo"] == "cos":
            self.dados["equipados"][item["slot"]] = item["valor"]
        self.salvar()
        return True, "Bought %s!" % item["nome"]

    def alternar_equipar(self, item_id):
        item = ITENS_POR_ID.get(item_id)
        if item is None or item["tipo"] != "cos" or not self.possui(item_id):
            return False
        eq = self.dados["equipados"]
        eq[item["slot"]] = 0 if eq[item["slot"]] == item["valor"] else item["valor"]
        self.salvar()
        return True

    def perks(self):
        total = {"municao": 0, "recarga": 0.0, "velocidade": 0.0, "vida": 0}
        for i in self.dados["itens"]:
            item = ITENS_POR_ID[i]
            if item["tipo"] == "perk":
                total[item["efeito"]] += item["valor"]
        return total

    def cosmeticos(self):
        eq = self.dados["equipados"]
        return [eq["nick"], eq["bala"], eq["aura"]]
