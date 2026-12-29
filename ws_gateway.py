"""General Action - servidor ONLINE para hospedagem gratuita (Render etc.).

Hospedagens gratuitas so aceitam trafego web (HTTP/WebSocket), nao TCP puro. Este arquivo liga o
Hub de sempre (salas por codigo de 4 letras) e coloca na frente uma porta WebSocket:

    jogador --wss://seu-app.onrender.com--> ws_gateway.py --TCP interno--> Hub

Uso local:  python ws_gateway.py [porta]      (porta vem da variavel PORT no Render)
"""
import asyncio
import os
import sys
import threading
from http import HTTPStatus

import websockets
from websockets.asyncio.server import serve

import server as srv
from contas import Contas

PORTA_INTERNA = 5555
contas = None


async def ponte(ws):
    try:
        leitor, escritor = await asyncio.open_connection("127.0.0.1", PORTA_INTERNA)
    except OSError:
        await ws.close(1011, "hub indisponivel")
        return

    async def ws_para_tcp():
        async for msg in ws:
            if isinstance(msg, str):
                msg = msg.encode("utf-8")
            escritor.write(msg)
            await escritor.drain()

    async def tcp_para_ws():
        while True:
            dados = await leitor.read(65536)
            if not dados:
                break
            await ws.send(dados)

    tarefas = [asyncio.ensure_future(ws_para_tcp()), asyncio.ensure_future(tcp_para_ws())]
    try:
        await asyncio.wait(tarefas, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tarefas:
            t.cancel()
        escritor.close()


def saude(conexao, requisicao):
    """GET normal (health check do Render e 'acordar') -> 200. WebSocket segue o fluxo normal."""
    if requisicao.headers.get("Upgrade", "").lower() != "websocket":
        estado = "OFF (no DATABASE_URL)" if contas is None else contas.estado
        return conexao.respond(HTTPStatus.OK, "General Action server is running\nAccounts: %s\n" % estado)
    return None


async def main(porta):
    async with serve(ponte, "0.0.0.0", porta, process_request=saude, ping_interval=None, max_size=2 ** 20):
        print("General Action (WebSocket) ouvindo na porta %d" % porta, flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    porta = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORT", "10000"))
    # Todos chegam como 127.0.0.1 pela ponte, entao o limite de salas por IP precisa ser global.
    hub = srv.Hub(PORTA_INTERNA, max_salas=20, max_salas_por_ip=20)
    contas = Contas.do_ambiente()
    hub.contas = contas
    hub.iniciar()
    if contas is not None:
        def _testar_banco():
            try:
                contas.preparar()
                print("Contas: banco pronto", flush=True)
            except Exception as e:
                contas.estado = "DATABASE ERROR"
                print("Contas: erro no banco: %s: %s" % (type(e).__name__, str(e)[:200]), flush=True)
        threading.Thread(target=_testar_banco, daemon=True).start()
    print("Hub interno na porta %d" % PORTA_INTERNA, flush=True)
    try:
        asyncio.run(main(porta))
    except KeyboardInterrupt:
        pass
    hub.parar()
