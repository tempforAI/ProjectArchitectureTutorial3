"""Conservative additional screening for a directly repeated 4–12 Han-character
phrase. Only emit a review when two different decoders on the same complete PCM
independently observe the same exact duplicate, at a unique place in the
source. No re-timing, no inferred phonemes; the old gates stay in effect.
"""
import re,unicodedata
def normalize(s):
    # Do not remove English/number boundaries and create artificial Han words.
    s=unicodedata.normalize('NFKC',s).lower()
    return ''.join(c for c in s if not(c.isspace() or unicodedata.category(c).startswith('P')))
def anchored_repeat(caption,reference,big,small):
    ref=normalize(reference); displays=normalize(caption);large=normalize(big);other=normalize(small)
    out=[];seen=set()
    for i in range(len(large)-7):
        for n in range(min(12,(len(large)-i)//2),3,-1):
            a=large[i:i+n]
            if (a in seen or large[i+n:i+2*n]!=a or len(set(a))<3 or not re.fullmatch('[\u3400-\u9fff]+',a)
              or ref.count(a)!=1 or (a+a) in ref or (a+a) in displays
              or other.count(a+a)!=1 or large.count(a+a)!=1):continue
            j=other.index(a+a);k=ref.index(a);left='';right=''
            for v in range(1,min(8,i,j,k)+1):
                if large[i-v:i]==other[j-v:j]==ref[k-v:k]:left=ref[k-v:k]
                else:break
            for v in range(1,min(8,len(large)-i-2*n,len(other)-j-2*n,len(ref)-k-n)+1):
                if large[i+2*n:i+2*n+v]==other[j+2*n:j+2*n+v]==ref[k+n:k+n+v]:right=ref[k+n:k+n+v]
                else:break
            if max(len(left),len(right))<4 or ref.count(left+a+right)!=1:continue
            seen.add(a);out.append({'kind':'same_exact_adjacent_four_plus_han_repetition','priority':'high','inserted_fragment':a,'expected_occurrences_in_source_cue':1,'observed_adjacent_copies_in_both':2,'matching_left_context':left,'matching_right_context':right,'source_normalized_index':k,'first_observation_index':i,'second_observation_index':j,'machine_flag_only':True})
    return out
