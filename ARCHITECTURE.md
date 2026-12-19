# Arquitetura da Aplicação — ZB Invest Panel

Este documento descreve a arquitetura técnica do **ZB Invest Panel**, uma aplicação full-stack para consulta, normalização e visualização de fundamentos e balanços históricos (**10 anos fiscais + TTM**) de ações da **B3**, **Nasdaq** e **NYSE**, utilizando fontes públicas e oficiais.

---

## 1. Visão Geral

```mermaid
flowchart LR
    YAML[(config/tickers.yaml)] --> API

    subgraph External["Fontes Externas (100% Gratuitas)"]
        CVM["CVM Dados Abertos\n(DFP, ITR, FCA)"]
        SEC["SEC EDGAR\n(XBRL companyfacts)"]
        YF["Yahoo Finance\n(Cotações e Dividendos)"]
    end

    subgraph Backend["Backend — FastAPI (Python)"]
        direction TB
        API["main.py\nAPI REST + StaticFiles"]
        SYNC["services/sync.py\nOrquestração"]
        PCVM["providers/cvm.py"]
        PSEC["providers/sec_edgar.py"]
        PMKT["providers/market.py"]
        CALC["services/calculator.py\nFórmulas Derivadas"]
        EXP["services/exporter.py\nCSV / XLSX"]
        DB["db.py\nSQLite"]
    end

    subgraph Storage["Persistência Local (backend/data/)"]
        SQLITE[(fundamentals.db)]
        RAW[(raw/cvm/*.zip\nraw/sec/*.json)]
    end

    subgraph Frontend["Frontend — React + Vite + Tailwind"]
        UI["App.tsx + FundamentalsTable.tsx\nTabela 23 colunas"]
    end

    UI <-->|HTTP JSON / Download| API
    API --> DB
    API --> SYNC
    API --> EXP
    SYNC --> PCVM
    SYNC --> PSEC
    PCVM --> CVM
    PCVM --> PMKT
    PSEC --> SEC
    PSEC --> PMKT
    PMKT --> YF
    PCVM --> CALC
    PSEC --> CALC
    PCVM <--> RAW
    PSEC <--> RAW
    SYNC --> DB
    DB <--> SQLITE
```

---

## 2. Estrutura de Diretórios

```text
zb-invest-panel/
├── config/
│   └── tickers.yaml                  # Fonte única de verdade dos ativos monitorados
├── backend/
│   ├── app/
│   │   ├── main.py                   # Entrypoint FastAPI, rotas REST e serviço do frontend
│   │   ├── config.py                 # Carregamento/validação do tickers.yaml (Pydantic)
│   │   ├── models.py                 # Contratos de dados (FundamentalRow, TickerSummary, FundamentalsResponse)
│   │   ├── db.py                     # Acesso SQLite (tabelas ticker_meta e fundamentals)
│   │   ├── providers/
│   │   │   ├── cvm.py                # Conector B3: DFP (anual), ITR (TTM) e FCA (CNPJ)
│   │   │   ├── sec_edgar.py          # Conector EUA: XBRL companyfacts (10-K e 10-Q/TTM)
│   │   │   └── market.py             # Conector yfinance: cotações históricas e DY
│   │   └── services/
│   │       ├── calculator.py         # Fórmulas derivadas padronizadas entre B3 e EUA
│   │       ├── sync.py               # Orquestração de coleta, persistência e tratamento de erro
│   │       └── exporter.py           # Geração de planilhas .xlsx (openpyxl) e .csv
│   ├── data/
│   │   ├── fundamentals.db           # Banco SQLite com métricas normalizadas
│   │   └── raw/                      # Cache bruto de ZIPs da CVM e JSONs da SEC
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.tsx                   # Estado global da tela, seleção de ativos, toolbar e exportação
│   │   ├── types.ts                  # Tipagem TypeScript espelhando backend/app/models.py
│   │   ├── api/client.ts             # Cliente HTTP para /api/*
│   │   └── components/
│   │       ├── FundamentalsTable.tsx # Tabela de 23 colunas (sticky Ano, grupos de cor, skeleton)
│   │       └── PriceChart.tsx        # Gráfico interativo de cotações históricas (últimos 10 anos)
│   ├── vite.config.ts                # Proxy /api -> :8000 (dev) e plugin Tailwind CSS v4
│   └── dist/                         # Bundle estático servido pelo FastAPI em produção
├── start.sh                          # Script de inicialização única (http://127.0.0.1:8000)
├── README.md
└── ARCHITECTURE.md
```

---

## 3. Fluxo de Dados

1. **Descoberta de ativos**: o backend lê `config/tickers.yaml` sob demanda (`load_config()`), permitindo adicionar ou remover ações sem reiniciar a aplicação.
2. **Leitura cache-first (`GET /api/fundamentals/{symbol}`)**:
   - Consulta as linhas já normalizadas na tabela `fundamentals` do SQLite.
   - Se o ativo ainda não estiver sincronizado e `auto_sync=true`, aciona automaticamente `sync_ticker()`.
3. **Sincronização (`POST /api/sync/{symbol}` ou `POST /api/sync`)**:
   - Roteia pelo campo `exchange`:
     - `B3` → `providers/cvm.py`
     - `NASDAQ` / `NYSE` → `providers/sec_edgar.py`
   - Ambos enriquecem os períodos com **Dividend Yield (DY)** via `providers/market.py` (`yfinance`).
   - Todas as linhas passam por `services/calculator.py` para garantir padronização de sinais, arredondamento e métricas derivadas.
   - O resultado é gravado de forma atômica no SQLite (`ticker_meta` + `fundamentals`).

---

## 4. Conectores de Dados e Regras Contábeis

### 4.1 B3 — CVM Dados Abertos (`backend/app/providers/cvm.py`)

- **Resolução de CNPJ**: resolve automaticamente via `fca_cia_aberta_valor_mobiliario_{ano}.csv` (sem necessidade de informar `cnpj` em `config/tickers.yaml`, com suporte opcional a override e fallback por raiz de 4 letras do ticker).
- **Demonstrações anuais (DFP)**: baixa via streaming em chunks e mantém em cache local os ZIPs anuais (`DRE`, `BPA`, `BPP`, `DFC_MI` com fallback para `DFC_MD`), fazendo leitura em *streaming* linha a linha diretamente sobre bytes (pré-filtragem por CNPJ antes da decodificação `latin-1` + `csv.DictReader`, sem `pandas`), sempre priorizando a visão **consolidada (`con`)**, `ORDEM_EXERC == 'ÚLTIMO'` e a maior `VERSAO` (tratando reapresentações).
- **Normalização de escala**: converte `ESCALA_MOEDA` (`MIL` ÷ 1.000; `UNIDADE` ÷ 1.000.000) para **milhões de reais (R$ Mi)**.
- **Mapeamento de contas**:
  - Contas fixas: `3.01` (Receita Líq), `3.05` (EBIT), `3.06` (Res Fin), `3.08` (Impostos), `3.10` (Op Desc), `3.11` (Lucro Líq), `1.01.01 + 1.01.02` (Caixa&Inv), `2.01.04 + 2.02.01` (Dívida), `2.03` (Patrimônio), `6.01` (FCO), `6.03` (FCF).
  - Contas analíticas por folha (`_get_leaf_sum`): **D&A** (`6.01.01.*`), **Capex** (`6.02.*`) e **Proventos pagos** (`6.03.*`) são extraídos apenas de contas-folha por regex sobre `DS_CONTA`, evitando dupla contagem entre contas-pai e subcontas.
- **Cálculo de TTM (ITR)**:
  - Contas de fluxo (DRE/DFC): $\text{TTM} = \text{DFP}_{\text{último ano}} + \text{ITR YTD}_{\text{atual}} - \text{ITR YTD}_{\text{ano anterior}}$.
  - Contas patrimoniais (BPA/BPP): posição direta do último ITR disponível.

### 4.2 Nasdaq / NYSE (EUA) — SEC EDGAR (`backend/app/providers/sec_edgar.py`)

- **Resolução de CIK**: consulta `company_tickers.json` (com cache local) usando o header `User-Agent` configurado em `tickers.yaml`.
- **Extração XBRL (`companyfacts/CIK{cik}.json`)**:
  - Utiliza listas priorizadas de tags `us-gaap` com fallback (ex.: `RevenueFromContractWithCustomerExcludingAssessedTax` → `Revenues` → `SalesRevenueNet`; `PaymentsOfDividends` → `PaymentsOfOrdinaryDividends` → `PaymentsOfDividendsCommonStock`).
  - Filtra demonstrações anuais (`10-K` / `10-K/A`) com duração entre 330 e 395 dias, preservando o fim do ano fiscal real de cada empresa (ex.: `12/AAAA` para GOOGL, `06/AAAA` para MSFT).
  - Calcula `Res Fin = PreTax - EBIT`, mantendo consistência aritmética da DRE.
  - **TTM**: identifica o último `10-Q` posterior ao último `10-K` e aplica a mesma fórmula de fluxo acumulado ($\text{10-K} + \text{YTD atual} - \text{YTD ano anterior}$), usando o balanço instantâneo do último `10-Q`.

### 4.3 Fórmulas Derivadas (`backend/app/services/calculator.py`)

Aplicadas de forma idêntica a todos os ativos:

| Métrica | Regra |
|---|---|
| `D&A` | Normalizado como negativo (`-abs(da)`) |
| `EBITDA` | `EBIT - D&A` (equivalente a `EBIT + \|D&A\|`) |
| `Mrg EBITDA` | `(EBITDA / Receita Líq) * 100` |
| `Mrg Líq` | `(Lucro Líq / Receita Líq) * 100` |
| `ROE` | `(Lucro Líq / Patrimônio) * 100` (quando Patrimônio > 0) |
| `DL/EBITDA` | `(Dívida - Caixa&Inv) / EBITDA`; retorna `null` (`-`) em situação de caixa líquido (`Caixa&Inv >= Dívida`) ou `EBITDA <= 0` |
| `Capex` | Normalizado como negativo (`-abs(capex)`) |
| `FCL` | `FCO + Capex` |
| `Payout` | `(Proventos / Lucro Líq) * 100` (quando Lucro Líq > 0) |
| `DY` | `(Soma de dividendos por ação nos 365 dias encerrados no período / Cotação de fechamento no período) * 100` via `yfinance` |

---

## 5. Persistência e Estratégia de Cache

A aplicação utiliza dois níveis de cache local em `backend/data/`:

1. **Cache bruto em disco (`backend/data/raw/`)**:
   - **CVM**: ZIPs históricos (> 1 ano atrás) têm TTL de **30 dias**; anos corrente/anterior têm TTL de **6 horas**.
   - **SEC EDGAR**: arquivos `company_tickers.json` e `CIK*.json` têm TTL de **12 horas**.
2. **Cache normalizado em SQLite (`backend/data/fundamentals.db`)**:
   - `ticker_meta`: metadados por símbolo (`symbol`, `exchange`, `currency`, `name`, `last_synced_at`, `sync_status`, `sync_error`).
   - `fundamentals`: linhas normalizadas com chave primária composta `(symbol, period_end, is_ttm)` e as 23 colunas.
   - `price_cache_meta` e `price_history`: série histórica diária de cotações dos últimos 10 anos (TTL de 6 horas).

---

## 6. API REST (`backend/app/main.py`)

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/health` | Healthcheck da API |
| `GET` | `/api/config` | Retorna configurações globais do `tickers.yaml` (`portfolio_name`, `years`, `scale`) |
| `GET` | `/api/tickers` | Lista ativos do `tickers.yaml` combinados com status de sincronização no SQLite |
| `GET` | `/api/fundamentals/{symbol}` | Retorna metadados e linhas dos últimos 10 anos + TTM (`auto_sync=true` por padrão) |
| `GET` | `/api/prices/{symbol}` | Retorna série histórica de cotações diárias dos últimos 10 anos (`?years=10&force=false`) |
| `POST` | `/api/sync` | Sincroniza todos os ativos do `tickers.yaml` (`?force=false`) |
| `POST` | `/api/sync/{symbol}` | Atualiza um ativo específico sob demanda (`?force=true`) |
| `GET` | `/api/export/{symbol}?format=xlsx\|csv` | Exporta a tabela formatada em Excel ou CSV |

---

## 7. Arquitetura do Frontend (`frontend/`)

- **Stack**: React 19 + TypeScript + Vite + Tailwind CSS v4 + Lucide Icons.
- **Componentização**:
  - `App.tsx`: gerencia lista de ativos (agrupados em `B3`, `NASDAQ` e `NYSE`), seleção, estado de carregamento/erro, menu de visibilidade de colunas, acionamento de refresh e menu de exportação.
  - `FundamentalsTable.tsx`: tabela declarativa guiada por metadados (`COLUMNS`), com coluna `Ano` fixa (`sticky left-0`), agrupamento cromático por categoria contábil, formatação condicional por célula, tooltip com valor exato e skeleton animado durante carregamento.
  - `PriceChart.tsx`: gráfico SVG responsivo de área/linha exibido abaixo da tabela com a cotação histórica dos últimos 10 anos, seletor de janela (`1A`, `3A`, `5A`, `10A`), métricas de resumo (último fechamento, variação, CAGR, mínima e máxima) e crosshair com tooltip interativo.
- **Modos de execução**:
  - **Integrado (`./start.sh`)**: FastAPI serve diretamente o build estático `frontend/dist` na rota `/` junto com a API em `/api/*` na mesma porta (`8000`).
  - **Desenvolvimento**: Vite (`npm run dev`) faz proxy de `/api/*` para `http://127.0.0.1:8000`.

---

## 8. Extensibilidade

- **Adicionar novas ações**: editar `config/tickers.yaml` e recarregar a página; na primeira abertura o ativo é sincronizado automaticamente.
- **Novos provedores de dados**: implementar um módulo em `backend/app/providers/` que retorne `(company_name, list[FundamentalRow])` aplicando `compute_derived_metrics()` e registrá-lo no roteamento de `backend/app/services/sync.py`.

---

## 9. Consumo de Recursos e Opções de Hospedagem

Como o backend FastAPI serve tanto a API REST quanto o bundle estático do frontend (`frontend/dist`) em um único processo, o footprint operacional da aplicação é baixo em uso normal, apresentando picos breves apenas durante a sincronização de arquivos da CVM.

### 9.1 Consumo Medido em Atividade

#### Memória RAM (processo Python/FastAPI — após otimização de *streaming* e *lazy import*)

| Cenário | RAM em uso (RSS) | Pico de RAM |
|---|---:|---:|
| Servidor iniciado em repouso (*idle*) | ~83 MB | ~84 MB |
| Navegação normal (leitura do cache SQLite) | ~87 MB | ~87 MB |
| Sincronização de ativo dos EUA (SEC EDGAR + `yfinance`) | ~160 MB | ~171 MB |
| Sincronização de ativo da B3 (CVM `DFP`/`ITR` + `yfinance`) | ~160 MB | ~171 MB |

> Com a leitura em *streaming* linha a linha dos ZIPs da CVM (sem carregar os CSVs inteiros em memória nem usar `pandas` no conector `cvm.py`) e carregamento sob demanda (*lazy import*) de `yfinance`/`pandas` apenas em `market.py`, o pico de RAM caiu de **~396 MB** para **~171 MB** (-57%). O consumo agora cabe com folga em ambientes de **512 MB de RAM**.

#### CPU

- **Em repouso / navegação em cache**: ~0% (não há jobs periódicos em background; consultas ao SQLite levam poucos milissegundos).
- **Durante sincronização**: ~0,3 s de CPU (~1,3 s de tempo real) para um ativo dos EUA e ~2,7 s de CPU (~3,1 s de tempo real com cache de ZIPs) para um ativo da B3. **1 vCPU compartilhada** atende com folga.

#### Disco (ambiente de produção)

| Componente | Tamanho típico | Comportamento de crescimento |
|---|---:|---|
| `backend/.venv` | ~282 MB | Fixo (dependências Python) |
| `backend/data/raw/cvm/` | ~183 MB | Fixo por janela de anos (os ZIPs anuais já contêm todas as empresas da B3) |
| `backend/data/raw/sec/` | ~20 MB | ~3 a 6 MB por ação dos EUA adicionada |
| `backend/data/fundamentals.db` | ~1 MB | Crescimento mínimo (fundamentos + 10 anos de cotações diárias) |
| `frontend/dist/` | ~308 KB | Fixo (`frontend/node_modules` é necessário apenas em tempo de build) |
| **Total em produção** | **~490 MB** | **1 a 2 GB de disco persistente** garantem folga |

#### Rede

- **Navegação normal**: algumas dezenas de KB de JSON por ativo (servidos do SQLite).
- **Sincronização**: ~180 MB uma única vez para o histórico de 10 anos de `DFP` da CVM (TTL de 30 dias para anos fechados), ~30 MB por `ITR` ao expirar o TTL de 6 horas, e ~3 a 6 MB por ativo dos EUA na SEC EDGAR (TTL de 12 horas).

### 9.2 Requisitos Mínimos Recomendados

- **CPU**: 1 vCPU compartilhada
- **RAM**: 512 MB (recomendado 1 GB para maior folga com SO + múltiplas requisições)
- **Disco**: 2 GB persistentes (para manter `fundamentals.db` e o cache `backend/data/raw/`)
- **Rede**: acesso HTTPS de saída liberado para `dados.cvm.gov.br`, `sec.gov` e Yahoo Finance

### 9.3 Opções Gratuitas de Hospedagem Compatíveis

| Opção | Recursos gratuitos | Persistência de disco | Adequação à stack | Observações |
|---|---|---|---|---|
| **Oracle Cloud Always Free** | Até 4 OCPUs ARM, 24 GB RAM, 200 GB disco (ou 2× AMD Micro 1 GB) | Sim | **Excelente** | Melhor opção 24/7 sem *sleep*; requer cartão na criação da conta para verificação. |
| **Google Cloud Free Tier (`e2-micro`)** | 1 VM `e2-micro` (1 GB RAM, 30 GB disco) em regiões elegíveis dos EUA | Sim | **Boa** | Roda com folga na RAM atual; atenção ao limite de 1 GB/mês de tráfego de saída grátis. |
| **Hugging Face Spaces (Docker)** | Container 2 vCPUs, 16 GB RAM | Não (efêmero) | **Boa (com ressalva)** | Sem cartão e RAM de sobra; ao dormir/reiniciar, o SQLite e o cache CVM/SEC são recriados sob demanda. |
| **Render Free / Koyeb Free** | 512 MB RAM, container gerenciado | Não (efêmero) | **Viável (com ressalvas)** | Com o pico reduzido para ~171 MB já comporta a execução em 512 MB, mas ainda sofre com *sleep* por inatividade e perda do cache em disco efêmero. |
| **Auto-hospedagem + Cloudflare Tunnel** | Hardware próprio (PC/mini-PC/Raspberry Pi) | Sim | **Excelente** | Custo zero de nuvem, HTTPS automático e opção de login via Cloudflare Access (grátis até 50 usuários). |

> **Não recomendado**: **PythonAnywhere Free**, devido às restrições de whitelist para acesso HTTP externo e limitações para ASGI/FastAPI no plano gratuito.
