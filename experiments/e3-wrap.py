import re
def wrap(p,pattern):
    s=open(p).read()
    s,n=re.subn(r'(?m)^((?:@inline\(always\)\n)?)(?=(?:pub )?fn (?:%s))'%pattern, r'\1@overflow(wrap)\n', s)
    open(p,'w').write(s); print(p,n)
wrap('s1ap/codec.blood', r'Reader\.|width\(|octets\(|check_used\(')
wrap('s1ap/runtime.blood', r'take_str\(|dec_|join_fragments\(|skip_additions\(|Ctx\.take\(')
wrap('s1ap/typed.blood', r'dec_|open_|body_|wrapped_|decode_message\(')
