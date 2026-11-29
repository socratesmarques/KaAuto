# KaAuto

Aplicativo desktop em Python que utiliza OCR e inteligência artificial para sugerir respostas em quizzes próprios, de teste ou autorizados. Compatível com Windows e Linux (X11).

## Instalação

### Windows

1. Instale o [Python 3.12 (64 bits)](https://www.python.org/downloads/) e o [Git](https://git-scm.com/downloads).
2. Abra o PowerShell e execute:

```powershell
git clone https://github.com/socratesmarques/KaAuto.git
cd KaAuto
.\iniciar.bat
```

Também é possível baixar o ZIP do repositório, extrair os arquivos e abrir `iniciar.bat`.

### Linux

1. Instale o Git, o Python 3.12 e o suporte a `venv`. Verifique se `python3 --version` indica a versão 3.12.
2. Use uma sessão gráfica X11. No Wayland, a captura global e a automação podem não funcionar.
3. Abra o terminal e execute:

```bash
git clone https://github.com/socratesmarques/KaAuto.git
cd KaAuto
sh iniciar.sh
```

Os scripts criam o ambiente virtual, instalam as dependências e abrem o aplicativo automaticamente. Na primeira utilização do OCR, é necessário acesso à internet para baixar os modelos.

## Configurar a IA

### Ollama (local e gratuito)

1. Instale o [Ollama](https://ollama.com/download) para o seu sistema e deixe o serviço em execução.
2. Baixe um modelo pelo terminal (Windows ou Linux):

```bash
ollama pull qwen3:4b
```

Para computadores menos potentes, uma alternativa é `ollama pull qwen2.5:1.5b`.

3. No KaAuto, selecione **Ollama local · grátis**, atualize a lista de modelos se necessário e escolha o modelo instalado.

Também é possível utilizar a OpenAI ou outro provedor compatível, informando a URL base, o modelo e a chave de API.

## Como utilizar

Abra um quiz próprio ou autorizado com o enunciado e as alternativas visíveis. Selecione o provedor de IA e clique em **Iniciar**. O aplicativo exibe a sugestão de resposta, que pode conter erros. Revise as sugestões antes de utilizá-las.

## Simulador local

Com o ambiente virtual já criado, execute em outro terminal:

**Windows:**

```powershell
.\.venv\Scripts\python.exe -m simulator
```

**Linux:**

```bash
.venv/bin/python -m simulator
```

Acesse http://127.0.0.1:8765 no navegador e selecione **Simulador local** no KaAuto.

## Testes

**Windows:**

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

**Linux:**

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

A integração com Ollama e o overlay foram testados em Linux/X11. A validação completa desses recursos no Windows ainda está pendente.
