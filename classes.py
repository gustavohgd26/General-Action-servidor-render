"""Classes de personagem do General Action (compartilhado pelo jogo e pelo servidor).

Todos os numeros de equilibrio ficam aqui: mude a vontade para ajustar o jogo.
  hp         vida maxima
  vel        multiplicador de velocidade (1.0 = 180 px/s)
  dano       dano de UM tiro direto (a granada causa so dano em area)
  dano_area  dano da explosao (0 = sem explosao)     raio = raio da explosao em pixels
  vel_bala   velocidade da bala (px/s)               vida = quanto tempo a bala voa (s)
  municao    tiros por pente                         recarga = tempo de recarga (s)
  cooldown   intervalo minimo entre tiros (s)        espalha = imprecisao em graus
  auto       True = segurar o botao do mouse atira em rajada
"""

CLASSES = [
    dict(id="sniper", nome="SNIPER", img="class_sniper.png",
         desc="Long range and heavy shots. Two hits to kill.",
         hp=80, vel=0.90, dano=60, dano_area=0, raio=0, vel_bala=1000.0, vida=2.0,
         municao=5, recarga=3.0, cooldown=0.90, espalha=0.0, auto=False),
    dict(id="gunslinger", nome="GUNSLINGER", img="class_gunslinger.png",
         desc="Fast and agile. Quick-firing pistols.",
         hp=100, vel=1.15, dano=20, dano_area=0, raio=0, vel_bala=560.0, vida=1.5,
         municao=12, recarga=2.0, cooldown=0.15, espalha=0.0, auto=False),
    dict(id="explosive", nome="EXPLOSIVE", img="class_explosive.png",
         desc="Grenades that hurt everyone in an area.",
         hp=100, vel=1.00, dano=0, dano_area=50, raio=75, vel_bala=380.0, vida=1.2,
         municao=4, recarga=3.5, cooldown=0.80, espalha=0.0, auto=False),
    dict(id="heavy", nome="HEAVY", img="class_heavy.png",
         desc="Tough but slow. Hold the mouse for a spray of bullets.",
         hp=160, vel=0.75, dano=12, dano_area=0, raio=0, vel_bala=480.0, vida=1.3,
         municao=40, recarga=4.0, cooldown=0.09, espalha=4.0, auto=True),
]

CLASSE_PADRAO = 1


def classe_valida(i):
    """Devolve um indice de classe valido (0..3) a partir de qualquer valor."""
    if type(i) is int and 0 <= i < len(CLASSES):
        return i
    return CLASSE_PADRAO
