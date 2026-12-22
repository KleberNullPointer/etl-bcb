# Qualidade de dados (Fase 3)

As regras de `src/quality.py` rodam **antes da carga**, sobre o DataFrame transformado (`fonte`, `cod_fonte`, `metrica`, `data`, `valor`).

## Severidades

| Severidade | Efeito |
|---|---|
| ERRO | Levanta `ErroQualidade` e bloqueia a execução inteira (nenhuma série é carregada) |
| AVISO | É registrado no log e a carga segue |

Por enquanto, os resultados ficam apenas no log.

## Regras

| # | Regra | Séries | Condição para o problema | Severidade |
|---|---|---|---|---|
| 1 | `serie_nao_vazia` | todas | Série esperada sem nenhuma linha (as demais regras são puladas) | ERRO |
| 2 | `chave_unica` | todas | `(fonte, cod_fonte, metrica, data)` repetido | ERRO |
| 3 | `sem_data_futura` | todas | Data posterior a hoje + 1 dia | ERRO |
| 4 | `serie_continua` | Selic | Lacuna entre dias corridos | ERRO |
| 5 | `serie_mensal` | IPCA | Data fora do dia 1 ou mês faltando | ERRO |
| 6 | `dias_uteis` | dólar | Data em fim de semana ou intervalo maior que 5 dias | AVISO |
| 7 | `faixa_plausivel` | todas | Valor não numérico ou fora de [mín, máx] | AVISO |
| 8 | `salto_diario` | dólar | Variação absoluta acima de 5% entre datas consecutivas | AVISO |
| 9 | `frescor` | todas | Última data mais antiga que o limite da série | AVISO |

## Limiares

Definidos a partir do histórico carregado na silver (2016-01 a 2026-12).

| Série | Histórico observado | Faixa aceita | Frescor máximo |
|---|---|---|---|
| Dólar (BCB 1) | 3,0510 a 6,2086 | 2,0 a 10,0 | 7 dias |
| Selic meta (BCB 432) | 2,00 a 15,00 | 0,5 a 30,0 | 7 dias |
| IPCA (BCB 433) | -0,68 a 1,62 | -2,0 a 4,0 | 80 dias |

- **Faixas:** deixam folga acima e abaixo do histórico. Valores negativos do IPCA são deflação legítima (13 meses).
- **Salto do dólar (5%):** fica acima do percentil 99,9 (4,52%). O máximo observado foi 9,19% (26/10/2026), em uma sequência coerente.
- **Intervalo do dólar (5 dias):** é o maior intervalo observado.
- **Data futura (1 dia de folga):** a API usa UTC e pode estar um dia à frente do horário local.
- **Frescor do IPCA (80 dias):** a data é o dia 1 do mês de referência e o valor sai por volta do dia 10 do mês seguinte, então o atraso normal vai de cerca de 40 a 70 dias.

## Como usar

```python
problemas = validar(df)  # levanta ErroQualidade se houver algum ERRO
```

Uma série nova precisa de uma entrada em `CONFIG_QUALIDADE`; sem ela, a validação falha com `KeyError`.

## Limitações e pendências

- As regras de salto e faixa avaliam o histórico inteiro a cada execução, então avisos antigos se repetem.
- As regras pós-carga (10 e 11) foram adiadas.