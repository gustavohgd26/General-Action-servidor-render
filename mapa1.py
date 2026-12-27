"""Mapa 1 (gerado por gerar_mapa.py a partir de novo.png). Nao edite a mao."""

# Paredes (x, y, largura, altura) em coordenadas do jogo (900x500)
CAIXAS = [
    (92, 0, 42, 325),
    (219, 227, 63, 174),
    (437, 48, 159, 65),
    (600, 225, 63, 174),
    (750, 174, 43, 325),
]

# Hexagono do objetivo
OBJ_X = 440
OBJ_Y = 306
RAIO_HEXAGONO = 55

# Spawns de cada time (dentro das capsules)
SPAWNS_VERDE = [(59, 188), (59, 224), (59, 259), (59, 295)]
SPAWNS_AZUL = [(822, 213), (822, 245), (822, 276), (822, 308)]

# Escadas: posicao no chao, indice da caixa em CAIXAS que ela alcanca e
# o ponto onde o jogador aparece em cima da plataforma
ESCADAS = [
    {'x': 63, 'y': 33, 'plataforma': 0, 'topo': (102, 33)},
    {'x': 415, 'y': 74, 'plataforma': 2, 'topo': (447, 74)},
    {'x': 617, 'y': 74, 'plataforma': 2, 'topo': (586, 74)},
    {'x': 822, 'y': 473, 'plataforma': 4, 'topo': (783, 473)},
]
