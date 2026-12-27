"""General Soccer: fisica da bola, compartilhada pelo jogo (offline) e pelo servidor (online).

Sem pygame, so matematica. Coordenadas do jogo (900x500).
Time GREEN defende o gol da esquerda, time BLUE defende o da direita:
  - bola no gol da ESQUERDA  -> ponto do BLUE
  - bola no gol da DIREITA   -> ponto do GREEN
"""
import math

LARGURA, ALTURA = 900, 500
RAIO_BOLA = 14

# Gols (x, y, largura, altura): a bola conta como gol quando o centro dela entra no retangulo
GOL_ESQ = (0, 139, 67, 226)
GOL_DIR = (829, 137, 71, 226)
GOL_ESQ_CENTRO = (33, 252)
GOL_DIR_CENTRO = (865, 250)

# Onde cada time comeca (perto do proprio gol)
SPAWNS_FUT_VERDE = [(150, 175), (150, 230), (150, 285), (150, 340)]
SPAWNS_FUT_AZUL = [(750, 175), (750, 230), (750, 285), (750, 340)]

ATRITO = 1.3          # a bola perde velocidade: v *= exp(-ATRITO * dt)
QUICAR = 0.7          # energia mantida ao bater na borda
VELOCIDADE_MAX = 750.0
FORCA_TIRO = 260.0    # empurrao que um tiro da na bola


def _dentro(x, y, r):
    return r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]


class Bola:
    def __init__(self):
        self.resetar()

    def resetar(self):
        self.x = LARGURA / 2.0
        self.y = ALTURA / 2.0
        self.vx = 0.0
        self.vy = 0.0

    def _limitar(self):
        v = math.hypot(self.vx, self.vy)
        if v > VELOCIDADE_MAX:
            self.vx *= VELOCIDADE_MAX / v
            self.vy *= VELOCIDADE_MAX / v

    def impulso(self, dx, dy, forca=FORCA_TIRO):
        """Empurrao na direcao (dx, dy) normalizada (ex.: um tiro)."""
        self.vx += dx * forca
        self.vy += dy * forca
        self._limitar()

    def atualizar(self, dt, empurradores=()):
        """Anda a bola por dt segundos.

        empurradores: lista de (x, y, vx, vy, raio) dos jogadores vivos.
        Devolve "blue", "green" ou None (None = ninguem fez gol neste passo).
        """
        passos = max(1, int(math.hypot(self.vx, self.vy) * dt / 8.0) + 1)
        h = dt / passos
        for _ in range(passos):
            self.x += self.vx * h
            self.y += self.vy * h

            for (px, py, pvx, pvy, pr) in empurradores:
                dx, dy = self.x - px, self.y - py
                d = math.hypot(dx, dy)
                minimo = pr + RAIO_BOLA
                if d < minimo:
                    nx, ny = (dx / d, dy / d) if d > 0.001 else (1.0, 0.0)
                    self.x, self.y = px + nx * minimo, py + ny * minimo
                    vn = self.vx * nx + self.vy * ny
                    alvo = max((pvx * nx + pvy * ny) * 1.5 + 90.0, vn)
                    if alvo > vn:
                        self.vx += (alvo - vn) * nx
                        self.vy += (alvo - vn) * ny
            self._limitar()

            if _dentro(self.x, self.y, GOL_ESQ):
                return "blue"
            if _dentro(self.x, self.y, GOL_DIR):
                return "green"

            # bordas do campo
            if self.x < RAIO_BOLA:
                self.x, self.vx = RAIO_BOLA, abs(self.vx) * QUICAR
            elif self.x > LARGURA - RAIO_BOLA:
                self.x, self.vx = LARGURA - RAIO_BOLA, -abs(self.vx) * QUICAR
            if self.y < RAIO_BOLA:
                self.y, self.vy = RAIO_BOLA, abs(self.vy) * QUICAR
            elif self.y > ALTURA - RAIO_BOLA:
                self.y, self.vy = ALTURA - RAIO_BOLA, -abs(self.vy) * QUICAR

        f = math.exp(-ATRITO * dt)
        self.vx *= f
        self.vy *= f
        if abs(self.vx) < 1.0 and abs(self.vy) < 1.0:
            self.vx = self.vy = 0.0
        return None

    def estado(self):
        return {"x": round(self.x, 1), "y": round(self.y, 1),
                "vx": round(self.vx, 1), "vy": round(self.vy, 1)}
