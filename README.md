# KaAuto

Aplicativo desktop em Python para ler e responder a perguntas de escolha única em quizzes próprios, de teste ou autorizados. O KaAuto captura a área visível da tela, reconhece o texto e mostra uma sugestão. O modo automático é opcional.

## Instalação no Windows

1. Instale o Python 3.12 de 64 bits com o Python Launcher (`py`).
2. Clone o repositório ou extraia o ZIP da branch principal.

   ```powershell
   git clone https://github.com/socratesmarques/KaAuto.git
   cd KaAuto
   ```

3. Execute `.iniciar.bat`. Na primeira vez, o script cria `.venv`, instala as dependências e abre o aplicativo. Ao iniciar o monitoramento pela primeira vez, o RapidOCR baixa os modelos ONNX para a pasta de dados do aplicativo. Confira o acesso à internet nessa etapa.

Para instalar e iniciar manualmente:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m kaauto
```

No Linux com sessão gráfica X11, execute `./iniciar.sh` com Python 3.12 e suporte a `venv`. O backend de captura e o clique precisam de uma sessão gráfica interativa. A automação foi implementada para Windows e Linux/X11 na tela principal. Em Wayland, a captura global e a automação podem estar indisponíveis.

## Configuração da API

- **URL base** é `https://api.openai.com/v1` por padrão. O provedor precisa aceitar `POST /chat/completions` e `response_format` com `json_object`.
- **Modelo** é `gpt-4o-mini` por padrão. Use o identificador disponibilizado pelo seu provedor.
- **Chave** pode ser inserida no campo da sessão ou fornecida por `KAAUTO_API_KEY`. A configuração padrão da OpenAI aceita também `OPENAI_API_KEY`. O aplicativo não grava a chave nas preferências, no SQLite ou nos logs. A URL base é validada e exige HTTPS para servidores externos.
- **Conf. p/ clique** define o limite para o modo automático. A porcentagem exibida é a menor entre a confiança do OCR e a estimativa informada pelo modelo. Ela não é uma probabilidade calibrada de acerto.

O provedor recebe o enunciado e as alternativas transcritos. As imagens ficam no aplicativo. O uso de um provedor externo está sujeito à conta e à cobrança desse provedor.

## Uso

1. Abra o quiz em uma tela que mostre tanto o enunciado quanto as alternativas clicáveis. Mantenha fixos o tamanho e a posição da janela, o zoom e a escala da tela.
2. No KaAuto, informe a tela e a quantidade de alternativas. Clique em **Selecionar regiões** com o quiz aberto atrás do KaAuto. Arraste um retângulo ao redor do enunciado, depois de cada alternativa, na ordem em que serão exibidas no monitor. Inclua margem suficiente para as perguntas longas e mantenha o centro de cada retângulo dentro do respectivo botão. Deixe o cronômetro, imagens, ícones e indicadores de pontuação fora das regiões. Salve.
3. Clique em **Iniciar** e volte ao quiz. Deixe o KaAuto ao lado do quiz ou minimizado, para que ele não cubra a área capturada. A aba **Monitor** exibe o texto reconhecido, a resposta sugerida e os tempos. A aba **Histórico** guarda as últimas respostas, a origem e o resultado, mesmo depois de fechar o aplicativo.
4. Para habilitar cliques, marque **Clicar automaticamente** e mantenha a janela calibrada em foco. As regiões ficam salvas, mas a vinculação à janela é feita a cada abertura do KaAuto. Refaça a seleção antes de usar o automático após reabrir o aplicativo ou se mover a janela. Para desarmar o clique durante a partida, desmarque a opção ou leve o cursor ao canto da tela antes de um próximo clique. Você também pode interromper o monitoramento.

O aplicativo lê perguntas textuais com 2 a 6 alternativas em posições estáveis. Perguntas que dependem de imagens, vídeos ou áudio exigem julgamento humano. Na visualização padrão em que o participante vê apenas cores ou símbolos, não há texto suficiente para detectar a pergunta. Use a opção do Kahoot de exibir perguntas e respostas nos dispositivos, quando disponível para a sua partida. Se o layout ou a quantidade de opções mudar, interrompa e selecione novamente as regiões.

O SQLite e os modelos ficam em `%LOCALAPPDATA%\KaAuto` no Windows e em `~/.local/share/KaAuto` no Linux com a configuração padrão. Para apagar o histórico e o cache, feche o aplicativo e remova `kaauto.sqlite3` e os arquivos auxiliares `-wal` e `-shm`, se existirem.

## Simulador local

Em um terminal separado, inicie o quiz e a API de teste:

```powershell
.\.venv\Scripts\python.exe -m simulator
```

No Linux, use `.venv/bin/python -m simulator`. Abra **http://127.0.0.1:8765** no navegador. No KaAuto, clique em **Configurar simulador local** e calibre o enunciado e os quatro botões. A API local compara o OCR com um gabarito fixo. A página inclui alternativas reordenadas, uma resposta de baixa confiança, uma resposta atrasada e uma pergunta com duas alternativas para testar outra calibração.

## Testes automatizados

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m simulator.benchmark
```

No Linux, substitua `.\.venv\Scripts\python.exe` por `.venv/bin/python`. O benchmark requer uma sessão gráfica com uma única tela e realiza cliques de mouse reais no simulador. Use um desktop de teste durante a execução. O script abre Chromium, verifica o texto com o gabarito, mede os cliques recebidos pela página, verifica o reaproveitamento de conexão e grava `benchmark-results.json`. Se o Chromium já estiver instalado, passe `--browser` com o caminho do executável. Para reutilizar os modelos baixados, passe `--models-dir` com o caminho da pasta `models` do aplicativo.

## Pipeline e latência

- **Captura e detecção.** O MSS captura a união das regiões calibradas até 35 vezes por segundo. O OpenCV compara apenas os recortes marcados. Duas capturas consecutivas semelhantes antecedem o OCR.
- **OCR.** O RapidOCR usa PP-OCRv5 Mobile com reconhecimento latino. Um mosaico das regiões evita uma inferência do detector por alternativa. Para opções curtas, o reconhecimento direto de texto de alto contraste recupera dígitos isolados que o detector pode perder. Há no máximo um OCR em execução para evitar acúmulo de quadros. Uma mudança invalida o trabalho da pergunta anterior.
- **Cache e API.** O SQLite usa um índice por provedor, modelo, enunciado e conjunto de alternativas. O cache guarda o texto da opção e o mapeia à posição atual se a ordem mudar. Quando os pixels dos recortes são idênticos a uma leitura armazenada, uma assinatura visual permite pular o OCR. A API usa um cliente HTTP assíncrono com conexões persistentes. A consulta ainda em andamento é cancelada quando entra outra pergunta.
- **Clique.** O PyAutoGUI atua apenas acima do limite de confiança, quando a janela vinculada continua em foco e as regiões continuam visíveis. Uma captura nova verifica a pergunta antes do clique. A mesma pergunta visível não é processada novamente até outra pergunta ou um intervalo efetivamente vazio.
- **Medição.** Captura e detecção se referem ao quadro enviado ao OCR. Estabilização é o intervalo entre o primeiro quadro alterado e o quadro estável. Total mede do primeiro quadro alterado até a resposta ou clique. O tempo da página até o clique é medido à parte no navegador e também inclui a espera pela primeira captura.

A interface roda na thread do Qt. Monitoramento, rede e SQLite rodam em uma thread de trabalho com `asyncio`. O OCR usa uma única thread de execução dedicada.

### Medição de referência

Linux Debian 13, X11/Xvfb em 1440 × 1000, Chromium 156, Python 3.12.14, CPU AMD EPYC
9V74 com cota de 2 vCPUs, modelos OCR já baixados e API simulada em loopback.

| Cenário | Amostras | Página até o clique |
| --- | ---: | ---: |
| Primeira leitura e consulta à API local | 8 | Mediana 286,4 ms, intervalo 219,5–381,5 ms |
| Repetição com alternativas reordenadas | 1 | 217,8 ms |
| Repetição com os mesmos pixels, sem OCR | 1 | 48,4 ms |

Nas oito consultas com clique, as medianas por etapa foram **0,33 ms** de captura,
**1,28 ms** de detecção, **29,40 ms** de estabilização, **224,43 ms** de OCR,
**0,89 ms** de cache, **2,85 ms** de API local e **5,66 ms** de verificação e clique.
A estabilização se sobrepõe à captura e à detecção. O total medido pelo aplicativo
teve mediana de **270,13 ms**.

O teste conferiu **12 transcrições e sugestões** com o gabarito e registrou **10 cliques
corretos**. Também verificou ausência de cliques duplicados, em modo manual, com
confiança insuficiente, após mudança da pergunta durante a consulta e com outra
janela em foco. As oito primeiras requisições da API compartilharam a mesma conexão
TCP. Em uma rodada anterior, sem cache visual e a 25 capturas por segundo, a
mediana para perguntas novas foi **307,5 ms** e a repetição visual ainda precisou
passar pelo OCR. O recorte adicional de margens foi descartado após trocar caracteres
em respostas do simulador. Windows, partidas ao vivo e APIs externas ficaram fora
desta medição.
