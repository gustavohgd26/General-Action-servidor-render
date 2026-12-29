"""Contas de usuario do General Action (lado do SERVIDOR).

Guarda nome, senha (so o hash, nunca a senha) e o progresso de cada jogador num banco:
  - DATABASE_URL = endereco de um PostgreSQL (ex.: Neon, gratis). Use este no Render.
  - CONTAS_SQLITE = caminho de um arquivo (so para testar no seu PC).
Sem nenhum dos dois, as contas ficam desligadas e o resto do servidor funciona normal.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time

import ordens

ITERACOES = 100_000            # PBKDF2; o servidor gratis e fraco, nao exagerar
NOME_OK = re.compile(r"[A-Za-z0-9_]{3,14}")
SENHA_MIN, SENHA_MAX = 6, 40
MAX_CONTAS = 5000
MAX_SESSOES = 5                # aparelhos logados ao mesmo tempo por conta

TABELAS = (
    "CREATE TABLE IF NOT EXISTS ga_contas (chave TEXT PRIMARY KEY, nome TEXT NOT NULL, sal TEXT NOT NULL, "
    "senha TEXT NOT NULL, iteracoes INTEGER NOT NULL, dados TEXT NOT NULL, versao INTEGER NOT NULL, "
    "criada BIGINT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS ga_sessoes (token TEXT PRIMARY KEY, chave TEXT NOT NULL, criada BIGINT NOT NULL)",
)


class Recusado(Exception):
    """Erro que pode ser mostrado ao jogador (texto em ingles)."""


def _hash_senha(senha, sal, iteracoes):
    return hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), bytes.fromhex(sal), iteracoes).hex()


def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Contas:
    def __init__(self, url="", sqlite_arquivo=""):
        self.url = url
        self.sqlite_arquivo = sqlite_arquivo
        self.estado = "not tested yet"
        self._pronto = False
        self._lock = threading.Lock()          # limites e criacao das tabelas
        self._lock_hash = threading.Lock()     # um hash por vez (nao travar as partidas)
        self._falhas = {}                      # chave -> horarios de senhas erradas
        self._criacoes = []
        self._tentativas = []

    @classmethod
    def do_ambiente(cls):
        bruto = os.environ.get("DATABASE_URL", "")
        # aceita tambem se colarem o comando inteiro: psql 'postgresql://...'
        achado = re.search(r"postgres(?:ql)?://[^\s'\"]+", bruto)
        arq = os.environ.get("CONTAS_SQLITE", "")
        if achado:
            return cls(url=achado.group(0))
        if arq:
            return cls(sqlite_arquivo=arq)
        return None

    # ---------------- banco ----------------
    def _conectar(self):
        if self.url:
            import psycopg
            return psycopg.connect(self.url, connect_timeout=15, prepare_threshold=None, client_encoding="utf8")
        return sqlite3.connect(self.sqlite_arquivo, timeout=10)

    def _sql(self, cur, comando, args=()):
        if not self.url:
            comando = comando.replace("%s", "?")
        cur.execute(comando, args)
        return cur

    def preparar(self):
        """Cria as tabelas (uma vez)."""
        with self._lock:
            if self._pronto:
                return
            con = self._conectar()
            try:
                cur = con.cursor()
                for comando in TABELAS:
                    self._sql(cur, comando)
                con.commit()
            finally:
                con.close()
            self._pronto = True
            self.estado = "ON"

    # ---------------- pedidos ----------------
    def tratar(self, pedido):
        """Recebe {"acao": ...} e devolve a resposta (nunca levanta erro)."""
        try:
            acao = pedido.get("acao")
            funcao = {"criar": self._criar, "entrar": self._entrar,
                      "sync": self._sync, "sair": self._sair}.get(acao)
            if funcao is None:
                raise Recusado("Unknown request")
            self.preparar()
            con = self._conectar()
            try:
                resposta = funcao(con, con.cursor(), pedido)
                con.commit()
            finally:
                con.close()
            self.estado = "ON"
            return resposta
        except Recusado as e:
            resposta = {"erro": str(e)}
            if str(e).startswith("Session expired"):
                resposta["sair"] = True
            return resposta
        except Exception as e:
            self.estado = "DATABASE ERROR"
            print("[contas] erro no banco: %s: %s" % (type(e).__name__, str(e)[:200]), flush=True)
            return {"erro": "Account database unavailable, try again"}

    def _limitar(self, lista, janela, maximo, texto):
        agora = time.monotonic()
        with self._lock:
            lista[:] = [t for t in lista if agora - t < janela]
            if len(lista) >= maximo:
                raise Recusado(texto)
            lista.append(agora)

    def _credenciais(self, pedido):
        nome, senha = pedido.get("nome"), pedido.get("senha")
        if not isinstance(nome, str) or not NOME_OK.fullmatch(nome):
            raise Recusado("Name: 3-14 letters, numbers or _")
        if not isinstance(senha, str) or not SENHA_MIN <= len(senha) <= SENHA_MAX:
            raise Recusado("Password: %d-%d characters" % (SENHA_MIN, SENHA_MAX))
        return nome, senha

    def _nova_sessao(self, cur, chave):
        token = secrets.token_urlsafe(32)
        self._sql(cur, "INSERT INTO ga_sessoes (token, chave, criada) VALUES (%s, %s, %s)",
                  (_hash_token(token), chave, int(time.time() * 1000)))
        self._sql(cur, "SELECT token FROM ga_sessoes WHERE chave = %s ORDER BY criada DESC", (chave,))
        for (velho,) in cur.fetchall()[MAX_SESSOES:]:
            self._sql(cur, "DELETE FROM ga_sessoes WHERE token = %s", (velho,))
        return token

    def _criar(self, con, cur, pedido):
        nome, senha = self._credenciais(pedido)
        chave = nome.lower()
        self._limitar(self._tentativas, 60, 30, "Server busy, wait a minute")
        self._sql(cur, "SELECT 1 FROM ga_contas WHERE chave = %s", (chave,))
        if cur.fetchone():
            raise Recusado("That name is already taken")
        self._sql(cur, "SELECT COUNT(*) FROM ga_contas")
        if cur.fetchone()[0] >= MAX_CONTAS:
            raise Recusado("No more accounts can be created")
        self._limitar(self._criacoes, 3600, 20, "Too many new accounts, try again later")
        sal = secrets.token_hex(16)
        with self._lock_hash:
            h = _hash_senha(senha, sal, ITERACOES)
        dados = ordens.limpar_dados(pedido.get("dados"))
        # ON CONFLICT: duas pessoas pedindo o mesmo nome ao mesmo tempo
        self._sql(cur, "INSERT INTO ga_contas (chave, nome, sal, senha, iteracoes, dados, versao, criada) "
                       "VALUES (%s, %s, %s, %s, %s, %s, 1, %s) ON CONFLICT (chave) DO NOTHING",
                  (chave, nome, sal, h, ITERACOES, json.dumps(dados), int(time.time())))
        if cur.rowcount != 1:
            raise Recusado("That name is already taken")
        return {"ok": True, "nome": nome, "token": self._nova_sessao(cur, chave), "versao": 1, "dados": dados}

    def _entrar(self, con, cur, pedido):
        nome, senha = self._credenciais(pedido)
        chave = nome.lower()
        self._limitar(self._tentativas, 60, 30, "Server busy, wait a minute")
        agora = time.monotonic()
        with self._lock:
            if len(self._falhas) > 1000:
                self._falhas = {k: v for k, v in self._falhas.items() if agora - v[-1] < 600}
            falhas = [t for t in self._falhas.get(chave, []) if agora - t < 600]
            if len(falhas) >= 5:
                raise Recusado("Too many wrong passwords. Wait 10 minutes")
        self._sql(cur, "SELECT nome, sal, senha, iteracoes, dados, versao FROM ga_contas WHERE chave = %s", (chave,))
        linha = cur.fetchone()
        with self._lock_hash:
            h = _hash_senha(senha, linha[1] if linha else "00" * 16, linha[3] if linha else ITERACOES)
        if not linha or not hmac.compare_digest(h, linha[2]):
            with self._lock:
                self._falhas[chave] = falhas + [agora]
            raise Recusado("Wrong name or password")
        with self._lock:
            self._falhas.pop(chave, None)
        return {"ok": True, "nome": linha[0], "token": self._nova_sessao(cur, chave),
                "versao": linha[5], "dados": ordens.limpar_dados(json.loads(linha[4]))}

    def _conta_da_sessao(self, cur, pedido):
        token = pedido.get("token")
        if isinstance(token, str) and 0 < len(token) <= 100:
            self._sql(cur, "SELECT chave FROM ga_sessoes WHERE token = %s", (_hash_token(token),))
            linha = cur.fetchone()
            if linha:
                return linha[0]
        raise Recusado("Session expired, log in again")

    def _sync(self, con, cur, pedido):
        """Envia o progresso se o aparelho partiu da versao atual; senao vale o que esta online."""
        chave = self._conta_da_sessao(cur, pedido)
        versao = pedido.get("versao")
        if not isinstance(versao, int):
            versao = 0
        if isinstance(pedido.get("dados"), dict):
            dados = ordens.limpar_dados(pedido["dados"])
            self._sql(cur, "UPDATE ga_contas SET dados = %s, versao = versao + 1 WHERE chave = %s AND versao = %s",
                      (json.dumps(dados), chave, versao))
            if cur.rowcount == 1:
                return {"ok": True, "versao": versao + 1}
        self._sql(cur, "SELECT dados, versao FROM ga_contas WHERE chave = %s", (chave,))
        linha = cur.fetchone()
        if not linha:
            raise Recusado("Session expired, log in again")
        if linha[1] == versao and not isinstance(pedido.get("dados"), dict):
            return {"ok": True, "versao": versao}
        return {"ok": True, "versao": linha[1], "dados": ordens.limpar_dados(json.loads(linha[0]))}

    def _sair(self, con, cur, pedido):
        token = pedido.get("token")
        if isinstance(token, str):
            self._sql(cur, "DELETE FROM ga_sessoes WHERE token = %s", (_hash_token(token),))
        return {"ok": True}
