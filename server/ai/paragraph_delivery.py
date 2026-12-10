"""Review and release immutable paragraphs, retaining deterministic proof gates."""
import json
from server.ai.answer_events import checkpoint, publish


def verified_paragraphs(message, review, finish):
    draft = json.loads(message.get('content') or '')
    if not isinstance(draft, dict) or not isinstance(draft.get('insights'), list):
        raise ValueError('Invalid answer draft')
    accepted, published, sources = [], [], {}
    insufficient = draft.get('insufficient_evidence') is True
    for proposed in draft['insights'][:5]:
        checkpoint()
        candidate = {'content': json.dumps({**draft, 'insights': [proposed]})}
        reviewed = review(candidate, published)
        checked = json.loads(reviewed.get('content') or '')
        items = checked.get('insights') if isinstance(checked, dict) else None
        # A verifier cannot smuggle additional unreviewed paragraphs into a block.
        if not isinstance(items, list) or len(items) != 1:
            insufficient = True
            continue
        result = finish(reviewed)
        if len(result['insights']) != 1:
            insufficient = True
            continue
        insight = result['insights'][0]
        if insight in published:
            continue
        insufficient |= result['insufficient_evidence']
        accepted.append(items[0])
        published.append(insight)
        for source in result['sources']:
            sources.setdefault(source['ref'], source)
        publish('paragraph', {'id': len(published), 'insight': insight,
                              'sources': result['sources']})
    checkpoint()
    final = finish({'content': json.dumps({**draft, 'insights': accepted,
                                          'insufficient_evidence': insufficient})})
    # First-introduced source ordering keeps the displayed citation numbers stable.
    final['sources'] = list(sources.values())
    return final
