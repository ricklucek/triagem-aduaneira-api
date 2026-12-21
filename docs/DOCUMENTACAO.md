# Atualização do manual de Gestão de Escopos

A documentação pública fica [no site](https://github.com/ricklucek/triagem-aduaneira/tree/main/app/documentacao/_content). Descreva o comportamento sem dados reais, credenciais, endereços internos ou instruções de implantação.

## Critério de revisão por PR

O check **Revisão do manual** roda em PRs para a main. Mudanças de fluxo, campo, permissão, validação, armazenamento ou tecnologia exigem revisar tanto o passo a passo quanto a referência técnica. O revisor deve comparar o comportamento novo com o trecho indicado.

- Site: atualize o artigo correspondente em app/documentacao/_content no mesmo PR. Alterar apenas o índice, tipos, testes ou layout não comprova atualização de conteúdo.
- API: abra um PR no site com a atualização. Registre na descrição do PR da API uma linha no formato `Manual: https://github.com/ricklucek/triagem-aduaneira/pull/NUMERO`, substituindo NUMERO pelo número real. O check exige que esse PR tenha alterado um artigo e já esteja integrado à main do site. Se o recurso ainda não estiver disponível, identifique isso no texto. Rode o check novamente após o merge do manual.
- Sem efeito no conteúdo: justifique na descrição em uma linha iniciada por `Sem impacto no manual:` e pelo menos 24 caracteres de motivo. Exemplo: `Sem impacto no manual: refatoração do cálculo sem mudar o resultado ou os dados persistidos.`
- PRs restritos a testes ou documentação não exigem justificativa. O check avalia arquivos e a declaração do autor, não se a explicação é correta. Rejeite referências sem relação com a mudança.

Para impedir que um PR seja integrado com falha, configure na proteção da main os requisitos de PR e de aprovação do check **Revisão do manual**. O workflow sozinho apenas informa o resultado.
