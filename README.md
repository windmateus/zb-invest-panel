# ZB Invest Panel — Fundamentos e Balanço (10 Anos + TTM)

Painel web de análise fundamentalista histórica (10 anos + TTM) para ações da **B3**, **Nasdaq** e **NYSE**, usando fontes 100% gratuitas e oficiais:

- **B3**: Dados Abertos da **CVM** (`DFP` anual + `ITR` trimestral para TTM) + `yfinance` para cotações/DY.
- **Nasdaq / NYSE (EUA)**: **SEC EDGAR** (`XBRL companyfacts`, `10-K` + `10-Q` para TTM) + `yfinance` para cotações/DY.

> Para detalhes de arquitetura, fluxo de dados, regras contábeis e cache, consulte [`ARCHITECTURE.md`](ARCHITECTURE.md).

![Tela do ZB Invest Panel exibindo fundamentos históricos (10 anos + TTM)](docs/zb-invest-panel.png)

## Configurar ações

Edite `config/tickers.yaml` para adicionar ou remover ativos:

```yaml
settings:
  portfolio_name: "CZB"
  years: 10
  scale: millions

tickers:
  - symbol: WEGE3
    exchange: B3
  - symbol: EGIE3
    exchange: B3
  - symbol: EZTC3
    exchange: B3
  - symbol: GOOGL
    exchange: NASDAQ
  - symbol: MSFT
    exchange: NASDAQ
  - symbol: KO
    exchange: NYSE
```

> Para ações da B3, não é necessário informar o CNPJ: ele é resolvido automaticamente via CVM FCA. Para ações dos EUA (Nasdaq e NYSE), o CIK é resolvido automaticamente via SEC EDGAR.

## Configuração do ambiente

### Backend (Python)

Caso esteja executando o projeto em uma nova máquina, após mover a pasta ou após atualizar a versão do Python, recrie o ambiente virtual `backend/.venv` e instale as dependências:

```bash
cd backend
rm -rf .venv
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> **Nota (Debian/Ubuntu sem `python3-venv`/`ensurepip`)**: se o comando acima falhar por falta do `ensurepip` e você já tiver o `pip` disponível via `python3 -m pip`, crie o ambiente virtual com `--without-pip`:
>
> ```bash
> cd backend
> rm -rf .venv
> python3 -m venv --without-pip .venv
> python3 -m pip --python .venv/bin/python install pip -r requirements.txt
> ```
>
> Evite copiar o diretório `backend/.venv` entre máquinas ou caminhos diferentes — se aparecer o erro `interpretador incorreto: Arquivo ou diretório inexistente`, recrie a `.venv` seguindo os passos acima.

### Frontend (opcional — apenas se alterar o código em `frontend/`)

```bash
cd frontend
npm install
npm run build
```

## Como executar

### Modo integrado (FastAPI servindo o frontend compilado)

```bash
./start.sh
```

Acesse: `http://127.0.0.1:8000`

### Modo desenvolvimento (backend + frontend com HMR)

```bash
# Terminal 1 — Backend
cd backend && .venv/bin/python -m uvicorn app.main:app --reload --port 8000

# Terminal 2 — Frontend
cd frontend && npm run dev
```
