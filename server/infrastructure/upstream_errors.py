"""Safe upstream error metadata; never retain provider messages or credentials."""
from urllib.parse import urlsplit
import re

PROVIDER_CODES=('insufficient_quota','rate_limit_exceeded','credit_balance_exhausted',
    'slow_down','organization_spend_limit_exceeded','project_spend_limit_exceeded',
    'organization_usage_limit_exceeded','server_is_overloaded')
BILLING_CODES=('insufficient_quota','credit_balance_exhausted','organization_spend_limit_exceeded',
    'project_spend_limit_exceeded','organization_usage_limit_exceeded')


class UpstreamError(ValueError):
    def __init__(self,status,*,service='upstream',provider_code=None,database_code=None):
        self.http_status=status if type(status) is int and 100<=status<=599 else None
        self.service=service if service in ('openai','database') else 'upstream'
        self.provider_code=provider_code if provider_code in PROVIDER_CODES else None
        safe_db=database_code if isinstance(database_code,str) and re.fullmatch(r'(?:[A-Z0-9]{5}|PGRST[A-Z0-9]{3,6})',database_code) else None
        self.database_code=safe_db
        suffix=' [code:'+safe_db+']' if safe_db else ''
        super().__init__('Upstream request failed: '+str(self.http_status)+suffix)


def provider_error(status,url,payload,database_code=None):
    try:service='openai' if urlsplit(url).hostname=='api.openai.com' else 'upstream'
    except ValueError:service='upstream'
    fields=payload.get('error') if isinstance(payload,dict) else None
    code=fields.get('code') if isinstance(fields,dict) else None
    return UpstreamError(status,service=service,provider_code=code,database_code=database_code)


def public_failure(error):
    """Only typed, sanitized errors can affect the user-facing classification."""
    if not isinstance(error,UpstreamError):return {}
    if error.service=='database':
        cancelled=error.database_code=='57014'
        return dict(code='database_cancelled' if cancelled else 'database_unavailable',
            message='The message database canceled the lookup, possibly because it took too long. Please retry your question.' if cancelled else
                    'The message database could not complete the lookup. Please retry later.',
            upstream_status=error.http_status)
    if error.service!='openai':return {}
    status=error.http_status
    if status==429 and error.provider_code in BILLING_CODES:
        code='openai_account_limit'
        message='OpenAI blocked the request because of an API credit or account limit. Check the API account’s billing and limits before retrying. This does not mean your messages are missing.'
    elif status==429 and error.provider_code in ('rate_limit_exceeded','slow_down'):
        code='openai_rate_limit'
        message='OpenAI is limiting requests right now. Wait before retrying. This does not mean your messages are missing.'
    elif status==429:
        code='openai_limit'
        message='OpenAI rejected the request (HTTP 429). The response did not identify whether this was a rate, credit, or account limit. This does not mean your messages are missing.'
    elif status in (401,403):
        code='openai_access'
        message='OpenAI did not authorize the request. Check MessageMind’s API key and permissions before retrying.'
    else:
        code='openai_unavailable'
        message='The OpenAI request could not be completed. Please try again later. This does not mean your messages are missing.'
    return dict(code=code,message=message,upstream_status=status)
