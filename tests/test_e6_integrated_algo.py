import unittest,copy,math
from basketball_tactics.e6.shot import plan_shot,terminal_arc
from basketball_tactics.e6.smooth import smooth_clip,variation_stats,robust_at

def fixture(kind='shot',n=150):
    fs=[];audit=[]
    for i in range(n):
        t=i*40;ps=[]
        for team in ['A','B']:
            for j in range(1,6):
                sid=f'{team}{j:02d}';x=26+j+(2 if i%2==0 else -2) if sid=='A01' else 15+j*10
                ps.append({'player_id':sid,'team_id':team,'x':x,'y':10+j*5,'position_source':'observed',
                    'break_before':i==0,'anchor_refs':[{'raw_player_id':sid}]})
        held=i<95
        b={'x':29 if held else 34,'y':15,'z':None,'position_source':'carrier_known_box' if held else 'e3_unresolved_display_hold',
            'holder_slot_hypothesis':'A01' if held else None,'carrier_track_hypothesis':1 if held else None,
            'carrier_roster_match':'matched' if held else 'unresolved','carrier_roster_distance_ft':1 if held else None,'break_before':i==0}
        f={'frame_index':i,'t_ms':t,'shot_id':1,'players':ps,'ball':b};fs.append(f)
        pixel=None
        if 95<=i<=130 and kind!='missing':
            u=(i-95)/35
            y=.58-1.55*u+1.30*u*u if kind=='shot' else .56-.18*u
            pixel={'x_px':(0.66-.32*u)*1920,'y_px':y*1080,'detector_confidence':.9}
        audit.append({'frame_index':i,'t_ms':t,'pixel_ball':pixel})
    return {'frames':fs,'policy':{},'summary':{}},audit,{(1,1):'A01'}

class Tests(unittest.TestCase):
    def test_arc(self):
        e,a,b=fixture();p=plan_shot(e['frames'],a,1920,1080,b)
        self.assertEqual(p['status'],'image_arc_detected');self.assertEqual(p['shooter_slot'],'A01');self.assertEqual(p['target_xy_ft'],[5.25,25])
    def test_pass_blocks_prior(self):
        e,a,b=fixture('pass');p=plan_shot(e['frames'],a,1920,1080,b)
        self.assertFalse(p['synthetic'])
    def test_prior(self):
        e,a,b=fixture('missing');p=plan_shot(e['frames'],a,1920,1080,b)
        # Tail missing from 3.76s to 5.96s = 2200ms, valid bounded assumed ending.
        self.assertEqual(p['status'],'assumed_terminal_shot')
        self.assertEqual(p['outcome'],'unknown')
        self.assertFalse(plan_shot(e['frames'],a,1920,1080,b,False)['synthetic'])
    def test_no_cut_crossing(self):
        e,a,b=fixture()
        for f in e['frames'][110:]:f['shot_id']=2
        p=plan_shot(e['frames'],a,1920,1080,b)
        self.assertFalse(p['synthetic'])
    def test_output_and_attachment(self):
        e,a,b=fixture();raw=copy.deepcopy(e);o=smooth_clip(e,a,b,1920,1080)
        self.assertEqual(raw,e)
        sh=o['terminal_shot'];f=o['frames'][sh['arrival_frame']]
        self.assertEqual([f['ball']['x'],f['ball']['y']],sh['target_xy_ft'])
        self.assertIsNone(f['ball']['z'])
        self.assertEqual(f['ball']['ball_phase'],'shot_flight_hypothesis')
        self.assertEqual(o['frames'][-1]['ball']['ball_phase'],'post_shot_unresolved')
        f=o['frames'][20];p=f['players'][0]
        self.assertEqual([p['x'],p['y']],[f['ball']['x'],f['ball']['y']])
        self.assertTrue(all(len(f['players'])==10 for f in o['frames']))
        self.assertEqual(sh['outcome'],'unknown')
    def test_adaptive_roughness(self):
        e,a,b=fixture();o=smooth_clip(e,a,b,1920,1080)
        r=variation_stats(e['frames'],e['frames'],{'A01'})
        q=variation_stats(o['frames'],e['frames'],{'A01'})
        self.assertLess(q['p95_acceleration_ft_s2'],r['p95_acceleration_ft_s2'])
        self.assertIn('A01',o['summary']['smoothed_player_slots'])
        self.assertNotIn('B01',o['summary']['smoothed_player_slots'])
    def test_linear_not_destroyed(self):
        ts=[i*40 for i in range(12)];pts=[[20+i*.1,10+i*.2] for i in range(12)]
        for i,p in enumerate(pts):
            q=robust_at(ts,pts,[1]*12,i,220)
            self.assertAlmostEqual(p[0],q[0],places=5);self.assertAlmostEqual(p[1],q[1],places=5)
if __name__=='__main__':unittest.main(verbosity=2)
