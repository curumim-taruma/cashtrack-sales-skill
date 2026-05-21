# Como Pesquisar Leads

## Estratégias de Pesquisa

### 1. Google Maps / Google Business
Buscar por segmento + cidade:
- `"salão de beleza" site:maps.google.com [cidade]`
- Ou no Google Maps direto, buscar pelo segmento

Coletar: nome da empresa, endereço, site (se tiver), telefone.
Em seguida buscar o email no site da empresa.

### 2. Web Search
```
"[segmento]" "[cidade]" email contato site:br
"consultório odontológico" "São Paulo" email contato
"agência de marketing" "Curitiba" fale conosco email
```

### 3. LinkedIn
- Buscar por cargo: "sócio", "proprietário", "dono", "CEO" + segmento + cidade
- Observar o perfil para encontrar email ou site da empresa

### 4. Reclame Aqui / Redes Sociais
- Empresas ativas no Instagram/Facebook são prospects quentes
- Muitas incluem email no perfil

### 5. Sebrae / Associações Comerciais
- Algumas associações publicam diretórios de empresas associadas
- ACMINAS, ACSP, CDL local, etc.

## Qualificação do Lead

Antes de registrar, confirmar:
1. É PME? (não franquia de grande rede, não filial de corporação)
2. Tem email de contato? (não só formulário)
3. Opera no Brasil? (CNPJ ativo)
4. Não é e-commerce puro?

## Registro no CSV

Arquivo: `assets/leads.csv`

```csv
empresa,responsavel,email,segmento,cidade,status,data_contato,notas
```

Exemplo:
```csv
Studio Bella Forma,Ana Lima,contato@studiobellaforma.com.br,salão de beleza,Curitiba,novo,,
Advocacia Mendes,Dr. Carlos Mendes,carlos@advocaciamendes.com.br,advocacia,São Paulo,novo,,
```

## Volume Recomendado
- Pesquisar 20–50 leads antes de começar a enviar
- Não enviar para mais de 20 leads/dia (evitar bloqueio de email)
- Priorizar qualidade: leads bem qualificados convertem mais

## ⚠️ Importante
- Nunca enviar o mesmo email duas vezes para o mesmo lead
- Registrar SEMPRE o status após cada ação no CSV
- SMTP do Hostinger pode ser bloqueado por volume alto — manter ritmo moderado
