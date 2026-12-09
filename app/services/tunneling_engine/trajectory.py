"""Statcast full-flight reconstruction. Feet, seconds, catcher coordinates.
No external dependencies. Fitted paths are not measured video frames.
"""
from dataclasses import dataclass
from math import isfinite, sqrt, hypot
FRONT = 17/12
MIDDLE = 17/24
BALL_RADIUS = 1.45/12

@dataclass(frozen=True)
class Trajectory:
    season: int
    x50: float
    z50: float
    vx: float
    vy: float
    vz: float
    ax: float
    ay: float
    az: float
    release_t: float
    front_t: float
    release_error_inches: float

    @property
    def duration(self): return self.front_t-self.release_t
    def at_reference_time(self,t):
        return (self.x50+self.vx*t+.5*self.ax*t*t,50+self.vy*t+.5*self.ay*t*t,self.z50+self.vz*t+.5*self.az*t*t)
    def at_elapsed(self,t):
        if not 0 <= t <= self.duration: raise ValueError('Elapsed time outside fitted flight')
        return self.at_reference_time(self.release_t+t)
    def at_plane(self,y): return self.at_reference_time(time_at_y(self.vy,self.ay,y))
    def first_ground_contact(self):
        # Check the descending crossing of the ball-center radius, not a simulated bounce.
        if self.at_elapsed(0)[2] <= BALL_RADIUS: return 0.0
        # Constant acceleration: split interval at the vertical turning point, if any.
        bounds=[self.release_t,self.front_t]
        if self.az:
            turn=-self.vz/self.az
            if bounds[0]<turn<bounds[1]: bounds.insert(1,turn)
        for lo,hi in zip(bounds,bounds[1:]):
            if self.at_reference_time(lo)[2]>BALL_RADIUS and self.at_reference_time(hi)[2]<=BALL_RADIUS:
                for _ in range(60):
                    mid=(lo+hi)/2
                    if self.at_reference_time(mid)[2]>BALL_RADIUS: lo=mid
                    else: hi=mid
                return (lo+hi)/2-self.release_t
        return None
    def flags(self):
        return [s for b,s in [(not .25<=self.duration<=.7,'unusual_flight_time'),(self.release_error_inches>1,'release_fit_residual_over_1_in'),(self.first_ground_contact() is not None,'fitted_ground_contact')] if b]

def time_at_y(vy,ay,y):
    d=50-y; disc=vy*vy-2*ay*d
    if not all(isfinite(v) for v in (vy,ay,y,disc)) or vy>=0 or disc<=0: raise ValueError('Invalid longitudinal fit')
    return 2*d/(-vy+sqrt(disc))

def reconstruct(row):
    season=int(row.get('season') or row['game_year'])
    if season not in (2025,2026): raise ValueError('Unsupported season; confirm plate plane')
    px,pz,vx,vy,vz,ax,ay,az,rx,ry,rz=(float(row[k]) for k in ('plate_x','plate_z','vx0','vy0','vz0','ax','ay','az','release_pos_x','release_pos_y','release_pos_z'))
    if not all(isfinite(v) for v in (px,pz,vx,vy,vz,ax,ay,az,rx,ry,rz)) or not FRONT<ry<=65: raise ValueError('Invalid tracking')
    ta=time_at_y(vy,ay,MIDDLE if season==2026 else FRONT); tr=time_at_y(vy,ay,ry); tf=time_at_y(vy,ay,FRONT)
    if tr>=tf: raise ValueError('Invalid flight duration')
    x50=px-vx*ta-.5*ax*ta*ta; z50=pz-vz*ta-.5*az*ta*ta
    err=12*hypot(x50+vx*tr+.5*ax*tr*tr-rx,z50+vz*tr+.5*az*tr*tr-rz)
    return Trajectory(season,x50,z50,vx,vy,vz,ax,ay,az,tr,tf,err)
