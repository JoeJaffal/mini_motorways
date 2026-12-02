"""Array implementation of released graph observations for local PPO sampling.

Final inference and all scored builds use CompetitionEnv. Validate this training
optimization on whole episodes against the official transitions before use.
"""
from common import np


class ArrayRollout:
    FAILURE_REWARD = INTERMEDIATE_REWARD = -4.

    def __init__(self, env):
        g = env._cmg
        self.g = g
        self.edges = np.array(g.edge_index)
        self.a,self.b = self.edges.T
        self.w = np.array(g.edge_length)
        self.fixed = np.array([g.graph_node_feature[n] for n in g.node_list])
        self.degree = np.array([g.node_degree_total[n] for n in g.node_list])
        self.nd_min = np.array([g.td_dict_min[n] for n in g.node_list])
        self.fd_min = np.array([g.td_face_min[f] for f in g.inner_facelist])
        self.nfaces = len(g.inner_facelist)
        faces = [[g.node_list.index(n) for n in f.nodes] for f in g.inner_facelist]
        self.ids = np.concatenate(faces)
        self.starts = np.cumsum([0]+list(map(len,faces[:-1])))
        self.incident = np.zeros((self.nfaces,len(g.node_list)),dtype=bool)
        for i,face in enumerate(faces):
            self.incident[i,face] = True
        self.face_pairs = np.array([[g.inner_facelist.index(p[0]),g.inner_facelist.index(p[-1])]
                                    for p in g.edge_face_index])
        self.outer_edges = self.face_pairs[:,0] == self.face_pairs[:,1]
        self.base_roads = np.array([e.road for e in g.edge_list],dtype=bool)
        self.base_dist = np.array(g.td_dict,dtype=float)
        self.k = int((~self.base_roads).sum())

    def reset(self):
        self.built = self.base_roads.copy()
        self.dist = self.base_dist.copy()
        self.road_degree = np.bincount(self.edges[self.built].ravel(),minlength=len(self.degree))
        self.step_no = self.access_step = self.stage = 0
        self.cost = 0.
        return self.observation()

    def observation(self):
        road = self.road_degree>0
        self.missing = ~self.incident[:,road].any(axis=1)
        interior = self.incident[self.missing].any(axis=0)
        allowed = (~self.built) & (road[self.a] | road[self.b])
        preferred = allowed & (interior[self.a] | interior[self.b])
        self.mask = preferred if preferred.any() else allowed
        d = self.dist.copy()
        inactive = np.flatnonzero(~road)
        d[inactive,inactive] = 1000.
        f = np.minimum.reduceat(d[self.ids],self.starts,axis=0)
        fd = np.minimum.reduceat(f[:,self.ids],self.starts,axis=1)
        np.fill_diagonal(fd,0.)
        self.ad = fd.sum()/(self.nfaces*(self.nfaces-1))
        avg = self.fd_min*(self.nfaces-1)/fd.sum(axis=1)
        s1 = self.access_step or self.step_no
        numer = [.5,s1/self.g.max_road_num,(self.step_no-s1)/self.g.max_road_num,
                 int(self.missing.sum())/self.g.max_interior_parcels]
        nodes = np.column_stack((self.fixed,self.road_degree/self.degree,road,interior,
                                 self.nd_min/self.dist.mean(axis=1)))
        interior_edge = self.missing[self.face_pairs].mean(axis=1)
        interior_edge[self.outer_edges] = 0.
        edge_dist = self.dist[self.a,self.b]
        edges = np.column_stack((self.built,self.w,interior_edge,
                                 avg[self.face_pairs].mean(axis=1),
                                 np.where(edge_dist==1000.,.8,self.w/edge_dist)))
        return [numer,nodes,edges,self.edges,self.mask.astype(float),np.eye(3)[self.stage]]

    def step(self, action, logger=None):
        e = int(np.asarray(action).item())
        assert self.mask[e]
        self.step_no += 1
        self.built[e] = True
        a,b = self.edges[e]
        self.road_degree[[a,b]] += 1
        before, missing = self.ad, self.missing.sum()
        via = self.dist[:,a,None]+self.w[e]+self.dist[b,None,:]
        self.dist = np.minimum(self.dist,np.minimum(via,via.T))
        self.cost += self.w[e]
        connected = self.incident[:,self.road_degree>0].any(axis=1).all()
        if connected and not self.access_step:
            self.access_step = self.step_no
        if self.stage==0 and (connected or self.step_no>=self.k//2):
            self.stage = 1
        elif self.stage==1 and self.step_no>self.k/2:
            self.stage = 2
        obs = self.observation()
        gain = missing-self.missing.sum()
        access = (-1 if self.missing.any() and gain==0 else gain)/self.g.max_del_interior_parcels
        delta = 0. if missing else (before-self.ad)/(before-self.g.f2f_avg_min)
        cost = self.w[e]/self.g.max_road_cost
        info = dict(connect_reward=access,travel_distance_reward=6.*delta,road_cost_reward=-.4*cost,
                    interior_parcels_num=self.missing.sum(),connecting_steps=self.access_step,
                    f2f_dis_avg=0,total_road_cost=self.cost,travel_distance_weight=6.,road_cost_weight=-.4)
        return obs,access+6.*delta-.4*cost,self.stage==2,info
