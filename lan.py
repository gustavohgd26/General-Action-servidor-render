"""General Action - descoberta de salas na rede local (sem internet, sem site).

O servidor responde a um "ping" UDP na porta 5557; o jogo envia esse ping em
broadcast e lista quem respondeu. Funciona no mesmo Wi-Fi/cabo ou no hotspot.
"""
import json
import socket
import threading
import time

PORTA_DESCOBERTA = 5557
PEDIDO = b"GENERAL_ACTION_DISCOVER_1"


class Responder:
    """Roda junto do servidor e responde aos pings. info_fn() devolve um dict."""

    def __init__(self, info_fn):
        self.info_fn = info_fn
        self._sock = None
        self._rodando = False

    def iniciar(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind(("0.0.0.0", PORTA_DESCOBERTA))
        except OSError:
            s.close()
            return False          # outra sala ja responde nesta maquina: tudo bem
        s.settimeout(0.5)
        self._sock = s
        self._rodando = True
        threading.Thread(target=self._loop, daemon=True).start()
        return True

    def _loop(self):
        while self._rodando:
            try:
                dados, addr = self._sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break
            if dados != PEDIDO:
                continue
            try:
                resp = json.dumps(self.info_fn()).encode("utf-8")
                self._sock.sendto(resp[:1000], addr)
            except Exception:
                pass

    def parar(self):
        self._rodando = False
        try:
            if self._sock:
                self._sock.close()
        except OSError:
            pass


def _broadcasts():
    alvos = ["255.255.255.255"]
    try:                                   # broadcast da sub-rede (ex.: 192.168.0.255)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        p = ip.split(".")
        if len(p) == 4 and ip != "127.0.0.1":
            alvos.append("%s.%s.%s.255" % (p[0], p[1], p[2]))
    except OSError:
        pass
    return alvos


def buscar(espera=1.2):
    """Procura salas na rede local. Devolve lista de dicts (nome, jogadores, maximo, modo, ip, porta)."""
    achados = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.2)
        for alvo in _broadcasts():
            try:
                s.sendto(PEDIDO, (alvo, PORTA_DESCOBERTA))
            except OSError:
                pass
        fim = time.time() + espera
        while time.time() < fim:
            try:
                dados, addr = s.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                d = json.loads(dados.decode("utf-8"))
                porta = int(d["porta"])
                if not 1 <= porta <= 65535:
                    continue
                achados[(addr[0], porta)] = {
                    "nome": str(d.get("nome", "General Action"))[:28],
                    "jogadores": max(0, min(99, int(d.get("jogadores", 0)))),
                    "maximo": max(1, min(99, int(d.get("maximo", 8)))),
                    "modo": "soccer" if d.get("modo") == "soccer" else "team",
                    "ip": addr[0], "porta": porta,
                }
            except (ValueError, KeyError, TypeError):
                continue
    finally:
        s.close()
    return list(achados.values())
