# Cadastro de Metas Sankhya

Aplicação em Streamlit para importação de metas comerciais no Sankhya via API, usando planilha Excel, com validação prévia, reaproveitamento de metas existentes e gravação dos detalhes em telas customizadas `AD_METVEND` e `AD_DETMET`.

## Visão geral

Este projeto automatiza o cadastro de metas por vendedor no Sankhya sem acesso direto ao banco Oracle. A integração utiliza `SankhyaClient`, autenticação via API, consultas com `execute_query()` e gravação com `save_record()`.

O app trabalha com as telas customizadas:

- `AD_METVEND`: matriz da meta por vendedor.
- `AD_DETMET`: detalhe da meta.

Regra principal:

`AD_METVEND.META = AD_DETMET.META`

O app nunca deve gravar detalhes sem uma `META` válida.

## Requisitos

- Python 3.12 ou superior
- Acesso ao Sankhya via API
- `sankhya_client.py` acessível no projeto ou configurado por caminho
- Dependências de `requirements.txt`

## Estrutura

- `app.py`: interface Streamlit
- `config.py`: leitura do `.env` e configurações
- `sankhya_api.py`: autenticação e wrappers da API
- `repository.py`: consultas e gravações nas entidades Sankhya
- `service.py`: regras de negócio da importação
- `validators.py`: leitura e validação da planilha
- `template_excel.py`: geração do modelo Excel
- `setup_credentials.py`: apoio opcional para keyring/Gerenciador de Credenciais
- `.env.example`: modelo de configuração
- `.gitignore`: exclusão de arquivos sensíveis e artefatos locais

## Instalação

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Configuração do `.env`

Copie `.env.example` para `.env` e preencha:

```env
SANKHYA_URL=
SANKHYA_USER=
SANKHYA_PASSWORD=
SANKHYA_APPKEY=
SANKHYA_TOKEN=
SANKHYA_SECRET=

ENTITY_META_MATRIZ=AD_METVEND
ENTITY_META_DETALHE=AD_DETMET

FIELD_GRUPO_DETALHE_SQL=CODGRUPOPROD
FIELD_GRUPO_DETALHE_API=CODGRUPOPROD

VIGMETINI_API_MODE=numero

INCLUIR_ANO_DETALHE=true
FIELD_ANO_DETALHE_API=ANOVIGENTE
ANOVIGENTE_API_MODE=codigo
ANOVIGENTE_2025=1
ANOVIGENTE_2026=2
ANOVIGENTE_2027=3

INCLUIR_QTD_META=true
FIELD_QTD_META_API=QTDMETA

INCLUIR_QTDPROMO=true
FIELD_QTDPROMO_API=QTDROMO
FIELD_QTDPROMO_SQL=QTDROMO
```

Observações:

- `SANKHYA_CLIENT_PATH` e `SANKHYA_ENV_PATH` são opcionais.
- O projeto aceita credenciais no `.env`.
- Se o `sankhya_client.py` do seu ambiente suportar keyring, `setup_credentials.py` pode ser usado como apoio opcional.

## Como executar

```bash
streamlit run app.py
```

## Layout da planilha

Colunas da planilha:

- `META`
- `CODVEND`
- `DESCRMETA`
- `ANOVIGENTE`
- `VIGMETINI`
- `CODGRUPROD`
- `DESCRMET`
- `VLRMET1`
- `QDTMETA`
- `QTDPROMO`
- `NOMEPARC`

O cabeçalho de negócio pode continuar usando `QTDPROMO`, mesmo quando o nome técnico enviado à API for diferente.

## Mapeamento para o Sankhya

- `META` -> `META`
- `CODGRUPROD` -> `CODGRUPOPROD`
- `VIGMETINI = Maio` -> `VIGMETINI = 5`
- `ANOVIGENTE = 2026` -> `ANOVIGENTE = 2`
- `QDTMETA` -> `QTDMETA`
- `QTDPROMO` -> `QTDROMO`
- `VLRMET1` -> `VLRMET1`
- `NOMEPARC` -> `NOMEPARC`
- `DESCRMET` -> `DESCRMET`

## Regras de matriz

1. Se `META` vier preenchida:
   - validar se existe em `AD_METVEND`
   - validar se pertence ao `CODVEND` da planilha
   - reutilizar essa `META`
   - nunca criar nova matriz

2. Se `META` vier vazia:
   - procurar metas por `CODVEND`
   - se existir uma única meta, reutilizar
   - se existir mais de uma, bloquear e pedir `META` na planilha
   - se não existir nenhuma, criar nova matriz

3. Nunca gravar `AD_DETMET` sem `META` válida.

## Segurança

- `.env` não deve ser versionado.
- Não suba tokens, senhas, `appkey` ou `secret`.
- `logs/` e `output/` ficam fora do versionamento.
- Planilhas reais, diagnósticos e retornos de importação não devem ir para o GitHub.
- O projeto não usa Oracle direto, `INSERT` direto nem geração manual de `CODDET`.

## Observações técnicas

- O app usa `authenticate(direct=True)` no mesmo padrão do projeto de referência.
- A prévia segura mostra o payload final antes da gravação.
- Há travas para impedir criação indevida de matriz quando `META` é informada.
- Conversões sensíveis, como `VIGMETINI`, `ANOVIGENTE`, `QDTMETA` e `QTDPROMO`, são controladas por configuração.
