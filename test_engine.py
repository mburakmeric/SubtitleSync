import tempfile
import unittest
from pathlib import Path
import numpy as np
from engine import Subtitle, fit_alignment, mask_for, timestamp, STAMP

class EngineTests(unittest.TestCase):
    def test_drift_and_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            rng=np.random.default_rng(2026)
            starts=np.cumsum(rng.uniform(2,9,260))+15
            ends=starts+rng.uniform(.7,2.2,260)
            text="\n\n".join(f"{i+1}\n{timestamp(a)} --> {timestamp(b)}\nTürkçe test" for i,(a,b) in enumerate(zip(starts,ends)))
            p=Path(tmp)/"source.srt"; p.write_text(text,encoding="utf-8")
            sub=Subtitle.load(p)
            for rate,offset in [(1.00035,10.6),(25/24,-6.0)]:
                n=int((ends[-1]*rate+abs(offset)+45)*10)
                y=mask_for(sub,rate,n,offset)
                levels=-53+25*y+rng.normal(0,3,n)
                result=fit_alignment(levels,sub)
                self.assertAlmostEqual(result.offset,offset,delta=.4)
                self.assertAlmostEqual(result.rate,rate,delta=.0005)
                out=Path(tmp)/"out.srt"; sub.write(out,result.rate,result.offset)
                self.assertEqual(STAMP.sub("TIME",sub.text),STAMP.sub("TIME",Subtitle.load(out).text))

if __name__=="__main__": unittest.main()
