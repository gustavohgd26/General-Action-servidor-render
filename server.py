"""General Action - servidor multiplayer (v2).

Pode rodar sozinho:   python server.py [porta] [max_jogadores] [team|soccer]
Servidor central:     python server.py hub [porta]   (varias salas por codigo de 4 letras)
ou embutido no jogo (botao CREATE!), que usa a classe Servidor abaixo.

Responsabilidades do servidor:
  - atribuir time e id para cada jogador (times equilibrados)
  - repassar posicao/mira dos jogadores e os tiros
  - controlar o objetivo (hexagono) ou a bola (General Soccer), o placar e o tempo da partida
  - creditar kills (o cliente que morreu informa quem atirou)

Protocolo: cada mensagem = 4 bytes (tamanho, big-endian) + JSON UTF-8.
Nao usa pickle de proposito: pickle vindo da rede deixa qualquer pessoa
executar codigo no PC de quem recebe.
"""
import json
import math
import random
import socket
import struct
import sys
import threading
import time

from mapa1 import OBJ_X, OBJ_Y, RAIO_HEXAGONO
from futebol import Bola, RAIO_BOLA
from classes import CLASSES, classe_valida
import lan

LARGURA, ALTURA = 900, 500
TEMPO_PARA_100 = 35.0
TEMPO_PARTIDA = 300.0
PAUSA_FIM = 10.0          # segundos entre o fim de uma partida e a proxima
TICK = 1 / 20             # 20 atualizacoes por segundo
MAX_MSG = 4096            # tamanho maximo aceito vindo de um cliente
MAX_EVENTOS_FILA = 200
MAX_EVENTOS_PACOTE = 60


def receber_exato(sock, n):
    buf = b""
    while len(buf) < n:
        parte = sock.recv(n - len(buf))
        if not parte:
            raise ConnectionError("conexao fechada")
        buf += parte
    return buf


def receber(sock):
    (tam,) = struct.unpack(">I", receber_exato(sock, 4))
    if tam > MAX_MSG:
        raise ValueError("mensagem grande demais")
    return json.loads(receber_exato(sock, tam).decode("utf-8"))


def enviar(sock, obj):
    corpo = json.dumps(obj).encode("utf-8")
    sock.sendall(struct.pack(">I", len(corpo)) + corpo)


def numero(valor, minimo, maximo):
    v = float(valor)
    if not math.isfinite(v):
        raise ValueError("numero invalido")
    return max(minimo, min(maximo, v))


def limpar_cos(c):
    """Cosmeticos equipados: [cor do nick, cor da bala, aura], cada um de 0 a 9."""
    if isinstance(c, list) and len(c) >= 3:
        return [int(numero(v, 0, 9)) for v in c[:3]]
    return [0, 0, 0]


def limpar_estado(d):
    """Valida posicao/mira/hp/nick. Retorna dict limpo ou None."""
    try:
        return {
            "x": numero(d["x"], 0, LARGURA),
            "y": numero(d["y"], 0, ALTURA),
            "mira_x": numero(d["mira_x"], -5000, 5000),
            "mira_y": numero(d["mira_y"], -5000, 5000),
            "hp": int(numero(d["hp"], 0, 200)),
            "nick": str(d["nick"])[:14],
            "morto": bool(d["morto"]),
            "andar": int(numero(d.get("andar", 0), 0, 1)),
            "cos": limpar_cos(d.get("cos")),
            "classe": classe_valida(d.get("classe")),
        }
    except (KeyError, TypeError, ValueError):
        return None


def limpar_tiros(lista):
    saida = []
    if not isinstance(lista, list):
        return saida
    for t in lista[:5]:
        try:
            saida.append({
                "x": numero(t["x"], 0, LARGURA),
                "y": numero(t["y"], 0, ALTURA),
                "dx": numero(t["dx"], -1, 1),
                "dy": numero(t["dy"], -1, 1),
                "andar": int(numero(t.get("andar", 0), 0, 1)),
            })
        except (KeyError, TypeError, ValueError):
            continue
    return saida


class Servidor:
    def __init__(self, porta=5555, max_jogadores=8, modo="team", nome="General Action"):
        self.porta = porta
        self.nome = str(nome)[:28] or "General Action"
        self._lan = None
        self.modo = "soccer" if modo == "soccer" else "team"
        self.bola = Bola()
        self.tiros_bola = []      # [x, y, dx, dy, vida] so para empurrar a bola
        self.vel = {}             # id -> [x, y, t, vx, vy] (velocidade estimada de cada jogador)
        self.max_jogadores = max(2, min(12, int(max_jogadores)))
        self.lock = threading.Lock()
        self.jogadores = {}        # id -> dados
        self.conexoes = {}         # id -> socket
        self.eventos = {}          # id -> fila de eventos a enviar
        self.chat_hist = {}        # id -> instantes das ultimas mensagens (anti-spam)
        self.prox_tiro = {}        # id -> instante em que pode atirar de novo (limite de cadencia)
        self.kill_creditada = {}   # id -> ja creditou a kill desta morte?
        self.proximo_id = 1
        self.codigo = None         # codigo de 4 letras quando a sala vive dentro de um Hub
        self.criador_ip = None
        self.vazia_desde = None
        self.rodada = 0
        self._sujo = False
        self._rodando = False
        self._sock = None
        self._resetar_partida()

    # ---------------- partida ----------------
    def _resetar_partida(self):
        self.progresso = 0.0
        self.pontos_blue = 0
        self.pontos_green = 0
        self.tempo = TEMPO_PARTIDA
        self.fim = False
        self.vencedor = ""
        self.fim_ts = 0.0
        self.rodada += 1
        self.bola.resetar()
        self.tiros_bola = []

    def _escolher_time(self, pref=None):
        """Time pedido pelo jogador (se ainda houver vaga: no maximo metade da sala); senao, equilibra."""
        azuis = sum(1 for j in self.jogadores.values() if j["time"] == "blue")
        verdes = sum(1 for j in self.jogadores.values() if j["time"] == "green")
        if pref in ("blue", "green"):
            vagas = (self.max_jogadores + 1) // 2
            if (azuis if pref == "blue" else verdes) < vagas:
                return pref
        return "green" if verdes < azuis else "blue"

    def _atualizar_partida(self, dt, agora):
        if not self.jogadores:
            if self._sujo:
                self._resetar_partida()
                self._sujo = False
            return
        if self.fim:
            if agora - self.fim_ts >= PAUSA_FIM:
                self._resetar_partida()
            return

        self.tempo -= dt
        if self.tempo <= 0:
            self.tempo = 0.0
            self.fim = True
            self.fim_ts = agora
            if self.pontos_blue > self.pontos_green:
                self.vencedor = "Blue"
            elif self.pontos_green > self.pontos_blue:
                self.vencedor = "Green"
            else:
                self.vencedor = "Empate"
            return

        if self.modo == "soccer":
            self._atualizar_futebol(dt)
            return

        azul = verde = 0
        for j in self.jogadores.values():
            if j["morto"]:
                continue
            if math.hypot(j["x"] - OBJ_X, j["y"] - OBJ_Y) <= RAIO_HEXAGONO:
                if j["time"] == "blue":
                    azul += 1
                else:
                    verde += 1
        if azul > 0 and verde > 0:
            return  # disputado: ninguem avanca
        if azul > verde:
            self.progresso += (100.0 / TEMPO_PARA_100) * dt
        elif verde > azul:
            self.progresso -= (100.0 / TEMPO_PARA_100) * dt
        self.progresso = max(-100.0, min(100.0, self.progresso))

        if self.progresso >= 100.0:
            self.pontos_blue += 1
            self.progresso = 0.0
            self.rodada += 1
        elif self.progresso <= -100.0:
            self.pontos_green += 1
            self.progresso = 0.0
            self.rodada += 1

    def _atualizar_futebol(self, dt):
        empurradores = []
        for pid, j in self.jogadores.items():
            if j["morto"]:
                continue
            v = self.vel.get(pid)
            empurradores.append((j["x"], j["y"], v[3] if v else 0.0, v[4] if v else 0.0, 25.0))

        # tiros: andam em passos curtos para nao atravessar a bola
        vivos = []
        passos = 4
        h = dt / passos
        for b in self.tiros_bola:
            acertou = False
            for _ in range(passos):
                b[0] += b[2] * 520.0 * h
                b[1] += b[3] * 520.0 * h
                if math.hypot(b[0] - self.bola.x, b[1] - self.bola.y) < RAIO_BOLA + 3:
                    self.bola.impulso(b[2], b[3])
                    acertou = True
                    break
            b[4] -= dt
            if not acertou and b[4] > 0 and 0 <= b[0] <= LARGURA and 0 <= b[1] <= ALTURA:
                vivos.append(b)
        self.tiros_bola = vivos

        gol = self.bola.atualizar(dt, empurradores)
        if gol:
            if gol == "blue":
                self.pontos_blue += 1
            else:
                self.pontos_green += 1
            self.bola.resetar()
            self.tiros_bola = []
            self.rodada += 1

    def _montar_pacotes(self):
        partida = {
            "progresso": self.progresso,
            "pontos_blue": self.pontos_blue,
            "pontos_green": self.pontos_green,
            "tempo": self.tempo,
            "fim": self.fim,
            "vencedor": self.vencedor,
            "rodada": self.rodada,
            "modo": self.modo,
        }
        if self.modo == "soccer":
            partida["bola"] = self.bola.estado()
        pacotes = []
        for pid, sock in self.conexoes.items():
            outros = {str(i): dict(d) for i, d in self.jogadores.items() if i != pid}
            fila = self.eventos.get(pid, [])
            self.eventos[pid] = fila[MAX_EVENTOS_PACOTE:]
            pacotes.append((sock, {"jogadores": outros, "partida": partida,
                                   "eventos": fila[:MAX_EVENTOS_PACOTE]}))
        return pacotes

    # ---------------- rede ----------------
    def iniciar(self):
        """Abre a porta. Levanta OSError se a porta ja estiver em uso."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform != "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", self.porta))
            s.listen()
        except OSError:
            s.close()
            raise
        s.settimeout(0.5)
        self._sock = s
        self._rodando = True
        self._t_aceitar = threading.Thread(target=self._aceitar, daemon=True)
        self._t_aceitar.start()
        threading.Thread(target=self._loop_tick, daemon=True).start()
        self._lan = lan.Responder(self._info_lan)       # aparece na lista de salas da rede local
        self._lan.iniciar()

    def _info_lan(self):
        return {"nome": self.nome, "jogadores": len(self.jogadores), "maximo": self.max_jogadores,
                "modo": self.modo, "porta": self.porta}

    def iniciar_sem_porta(self):
        """Sala de um Hub: so o relogio da partida; as conexoes chegam pelo Hub."""
        self._rodando = True
        threading.Thread(target=self._loop_tick, daemon=True).start()

    def parar(self):
        self._rodando = False
        if self._lan:
            self._lan.parar()
        try:
            if self._sock:
                try:
                    self._sock.shutdown(socket.SHUT_RDWR)    # acorda o accept() na hora (Linux)
                except OSError:
                    pass
                self._sock.close()
        except OSError:
            pass
        t = getattr(self, "_t_aceitar", None)
        if t is not None:
            t.join(1.0)                                      # so volta com a porta realmente livre
        with self.lock:
            socks = list(self.conexoes.values())
        for s in socks:
            try:
                s.close()
            except OSError:
                pass

    def _aceitar(self):
        while self._rodando:
            try:
                sock, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._atender, args=(sock, addr), daemon=True).start()

    def _loop_tick(self):
        ultimo = time.monotonic()
        while self._rodando:
            time.sleep(TICK)
            agora = time.monotonic()
            dt = agora - ultimo
            ultimo = agora
            with self.lock:
                self._atualizar_partida(dt, agora)
                pacotes = self._montar_pacotes()
            for sock, msg in pacotes:
                try:
                    enviar(sock, msg)
                except OSError:
                    pass  # a thread de leitura desse cliente faz a limpeza

    def _atender(self, sock, addr, hello=None):
        pid = None
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(1.5)   # o cliente novo manda logo o time preferido; cliente antigo nao manda nada
            pref = None
            ola = None
            if hello is not None:          # vindo de um Hub: a mensagem "hello" ja foi lida
                ola = {"hello": hello}
            else:
                try:
                    ola = receber(sock)
                except socket.timeout:
                    pass
            if isinstance(ola, dict) and isinstance(ola.get("hello"), dict):
                p = ola["hello"].get("time")
                if p in ("blue", "green"):
                    pref = p
            sock.settimeout(10)  # cliente mudo por 10s = desconectado
            with self.lock:
                if len(self.jogadores) >= self.max_jogadores:
                    cheio = True
                else:
                    cheio = False
                    pid = self.proximo_id
                    self.proximo_id += 1
                    meu_time = self._escolher_time(pref)
                    self.jogadores[pid] = {
                        "x": 450.0, "y": 250.0, "mira_x": 460.0, "mira_y": 250.0,
                        "time": meu_time, "hp": 100, "nick": "PLAYER", "morto": False, "andar": 0,
                        "cos": [0, 0, 0], "classe": 1,
                    }
            if cheio:
                enviar(sock, {"erro": "Server full"})
                return

            resposta = {"id": pid, "time": meu_time, "modo": self.modo}
            if self.codigo:
                resposta["sala"] = self.codigo
            enviar(sock, resposta)
            with self.lock:
                self.conexoes[pid] = sock
                self.eventos[pid] = []
                self.kill_creditada[pid] = False
                self.vel[pid] = [450.0, 250.0, time.monotonic(), 0.0, 0.0]
                self._sujo = True
            print(f"[+] jogador {pid} ({addr[0]}) entrou no time {meu_time}")

            while self._rodando:
                msg = receber(sock)
                if isinstance(msg, dict):
                    self._processar(pid, msg)
        except (OSError, ValueError, struct.error):
            pass
        finally:
            if pid is not None:
                with self.lock:
                    self.jogadores.pop(pid, None)
                    self.conexoes.pop(pid, None)
                    self.eventos.pop(pid, None)
                    self.kill_creditada.pop(pid, None)
                    self.vel.pop(pid, None)
                    self.prox_tiro.pop(pid, None)
                    self.chat_hist.pop(pid, None)
                print(f"[-] jogador {pid} saiu")
            try:
                sock.close()
            except OSError:
                pass

    def _chat(self, pid, j, texto, so_time):
        """Chat da partida (chamado com o lock). Limpa o texto e limita spam (4 msgs / 6 s)."""
        texto = "".join(c for c in texto if c.isprintable()).strip()[:80]
        if not texto:
            return
        agora = time.monotonic()
        hist = [t for t in self.chat_hist.get(pid, []) if agora - t < 6.0]
        if len(hist) >= 4:
            self.chat_hist[pid] = hist
            return
        hist.append(agora)
        self.chat_hist[pid] = hist
        ev = {"t": "chat", "de": pid, "nick": j["nick"], "time": j["time"], "msg": texto, "eq": so_time}
        for outro in list(self.conexoes):
            if so_time and self.jogadores.get(outro, {}).get("time") != j["time"]:
                continue
            fila = self.eventos.setdefault(outro, [])
            if len(fila) < MAX_EVENTOS_FILA:
                fila.append(ev)

    def _processar(self, pid, msg):
        limpos = limpar_estado(msg)
        tiros = limpar_tiros(msg.get("tiros"))
        matador = msg.get("matador")
        with self.lock:
            j = self.jogadores.get(pid)
            if j is None:
                return
            if limpos:
                j.update(limpos)
                agora = time.monotonic()
                ant = self.vel.get(pid)
                if ant is not None and agora - ant[2] > 0.004:
                    dt = agora - ant[2]
                    vx, vy = (j["x"] - ant[0]) / dt, (j["y"] - ant[1]) / dt
                    v = math.hypot(vx, vy)
                    if v > 400:
                        vx, vy = vx * 400 / v, vy * 400 / v
                    self.vel[pid] = [j["x"], j["y"], agora, 0.5 * ant[3] + 0.5 * vx, 0.5 * ant[4] + 0.5 * vy]

            if isinstance(msg.get("chat"), str):
                self._chat(pid, j, msg["chat"], bool(msg.get("chat_eq")))

            if tiros and not j["morto"]:
                cd = CLASSES[classe_valida(j.get("classe"))]["cooldown"] * 0.6
                for tiro in tiros:
                    agora_t = time.monotonic()
                    base = max(self.prox_tiro.get(pid, 0.0), agora_t - 0.15)
                    if base > agora_t:
                        continue                 # atirando mais rapido que a classe permite
                    self.prox_tiro[pid] = base + cd
                    ev = {"t": "tiro", "de": pid, "nick": j["nick"], "time": j["time"],
                          "cb": j["cos"][1], "cl": classe_valida(j.get("classe")), **tiro}
                    if self.modo == "soccer" and len(self.tiros_bola) < 200:
                        n = math.hypot(tiro["dx"], tiro["dy"])
                        if n > 0.001:
                            self.tiros_bola.append([tiro["x"], tiro["y"], tiro["dx"] / n, tiro["dy"] / n, 1.5])
                    for outro in list(self.conexoes):
                        if outro != pid:
                            fila = self.eventos.setdefault(outro, [])
                            if len(fila) < MAX_EVENTOS_FILA:
                                fila.append(ev)

            if not j["morto"]:
                self.kill_creditada[pid] = False
            elif (type(matador) is int and matador != pid and matador in self.conexoes
                  and not self.kill_creditada.get(pid, False)):
                self.kill_creditada[pid] = True
                fila = self.eventos.setdefault(matador, [])
                if len(fila) < MAX_EVENTOS_FILA:
                    fila.append({"t": "kill", "vitima": j["nick"]})


ALFABETO_SALA = "ABCDEFGHJKLMNPQRSTUVWXYZ"     # sem I e O (confundem com 1 e 0)


class Hub:
    """Servidor central: varias salas, cada uma com um codigo de 4 letras.

    O jogador cria uma sala (recebe o codigo), os amigos digitam o codigo.
    Todos so fazem conexao de SAIDA para o Hub, entao ninguem precisa abrir porta no roteador.
    """
    def __init__(self, porta=5555, max_salas=30, max_salas_por_ip=3):
        self.contas = None      # ligado pelo ws_gateway.py (so o servidor online tem contas)
        self.porta = porta
        self.max_salas = max_salas
        self.max_salas_por_ip = max_salas_por_ip
        self.salas = {}
        self.lock = threading.Lock()
        self._rodando = False
        self._sock = None

    def iniciar(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform != "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", self.porta))
            s.listen()
        except OSError:
            s.close()
            raise
        s.settimeout(0.5)
        self._sock = s
        self._rodando = True
        self._t_aceitar = threading.Thread(target=self._aceitar, daemon=True)
        self._t_aceitar.start()
        threading.Thread(target=self._limpar, daemon=True).start()

    def parar(self):
        self._rodando = False
        try:
            if self._sock:
                try:
                    self._sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                self._sock.close()
        except OSError:
            pass
        t = getattr(self, "_t_aceitar", None)
        if t is not None:
            t.join(1.0)
        with self.lock:
            salas = list(self.salas.values())
            self.salas.clear()
        for sala in salas:
            sala.parar()

    def _aceitar(self):
        while self._rodando:
            try:
                sock, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._atender, args=(sock, addr), daemon=True).start()

    def _limpar(self):
        """Fecha salas vazias ha mais de 30 s."""
        while self._rodando:
            time.sleep(5)
            agora = time.monotonic()
            fechar = []
            with self.lock:
                for cod, sala in self.salas.items():
                    if sala.jogadores:
                        sala.vazia_desde = None
                    elif sala.vazia_desde is None:
                        sala.vazia_desde = agora
                    elif agora - sala.vazia_desde > 30:
                        fechar.append(cod)
                removidas = [self.salas.pop(c) for c in fechar]
            for sala in removidas:
                sala.parar()
                print(f"[sala {sala.codigo}] fechada (vazia)")

    def _novo_codigo(self):
        for _ in range(200):
            cod = "".join(random.choice(ALFABETO_SALA) for _ in range(4))
            if cod not in self.salas:
                return cod
        return None

    def _criar(self, pedido, ip):
        modo = "soccer" if pedido.get("modo") == "soccer" else "team"
        try:
            maximo = int(pedido.get("max", 8))
        except (TypeError, ValueError):
            maximo = 8
        with self.lock:
            if len(self.salas) >= self.max_salas:
                return None, "Server busy, try again later"
            if sum(1 for s in self.salas.values() if s.criador_ip == ip) >= self.max_salas_por_ip:
                return None, "Too many rooms from your network"
            cod = self._novo_codigo()
            if cod is None:
                return None, "Server busy, try again later"
            sala = Servidor(0, maximo, modo)
            sala.codigo = cod
            sala.criador_ip = ip
            sala.iniciar_sem_porta()
            self.salas[cod] = sala
        print(f"[sala {cod}] criada por {ip} (modo {modo}, max {sala.max_jogadores})")
        return sala, None

    def _achar(self, codigo):
        cod = "".join(c for c in codigo.upper() if c.isalpha())[:4]
        with self.lock:
            sala = self.salas.get(cod)
        if sala is None or not sala._rodando:
            return None, "Room not found"
        return sala, None

    def _atender(self, sock, addr):
        try:
            sock.settimeout(3)
            ola = receber(sock)
            h = ola.get("hello") if isinstance(ola, dict) else None
            if not isinstance(h, dict):
                enviar(sock, {"erro": "Update your game"})
                return
            if isinstance(h.get("conta"), dict):       # login / sincronizacao de progresso
                if self.contas is None:
                    enviar(sock, {"erro": "Accounts are not set up on the server yet"})
                else:
                    enviar(sock, self.contas.tratar(h["conta"]))
                return
            if isinstance(h.get("criar"), dict):
                sala, erro = self._criar(h["criar"], addr[0])
            elif isinstance(h.get("sala"), str):
                sala, erro = self._achar(h["sala"])
            else:
                sala, erro = None, "Room code required"
            if erro:
                enviar(sock, {"erro": erro})
                return
            sala._atender(sock, addr, h)       # bloqueia ate o jogador sair
        except (OSError, ValueError, struct.error):
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass


def main_hub():
    porta = int(sys.argv[2]) if len(sys.argv) > 2 else 5555
    hub = Hub(porta)
    hub.iniciar()
    print(f"General Action HUB rodando na porta {porta} (salas por codigo de 4 letras)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nHub encerrado.")
        hub.parar()


def main():
    if len(sys.argv) > 1 and sys.argv[1].lower() == "hub":
        return main_hub()
    porta = int(sys.argv[1]) if len(sys.argv) > 1 else 5555
    maximo = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    modo = sys.argv[3] if len(sys.argv) > 3 else "team"
    servidor = Servidor(porta, maximo, modo)
    servidor.iniciar()
    print(f"General Action server rodando na porta {porta} (max {servidor.max_jogadores} jogadores, modo {servidor.modo})")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
        servidor.parar()


if __name__ == "__main__":
    main()
