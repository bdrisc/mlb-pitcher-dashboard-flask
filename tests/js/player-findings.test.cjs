const test = require("node:test");
const assert = require("node:assert/strict");
const { hitter, pitcher, choose, eligibleRank } = require("../../app/static/player-findings.js");
const hRank = {percentile:95,peer_count:100,pa:400,minimum_pa:357};
const pRank = {percentile:5,peer_count:100,bf:250,minimum_bf:171};
test("hitter requires actual metric support and reference eligibility",()=>{
  const data={stats:{discipline:{whiff_pct:{status:"ok",value:.15,denominator:100}}},percentiles:{whiff_pct:hRank}};
  assert.equal(hitter(data).length,1);
  data.stats.discipline.whiff_pct.denominator=19;
  assert.equal(hitter(data).length,0);
  data.stats.discipline.whiff_pct.denominator=100;
  data.percentiles.whiff_pct={...hRank,pa:30};
  assert.equal(hitter(data).length,0);
});
test("pitcher requires metric denominator even for qualified BF",()=>{
  const data={overall:{whiff_pct:12,percentiles:{whiff_pct:pRank}},finding_sample_counts:{swings:19}};
  assert.equal(pitcher(data).length,0);
  data.finding_sample_counts.swings=100;
  assert.equal(pitcher(data)[0].percentile,5);
});
test("family findings cannot overwrite a selected bucket",()=>{
  const data={group_by:"families",groups:[{key:"Fastballs",label:"Fastballs",discipline:{whiff_pct:{status:"ok",value:.4,denominator:100}},percentiles:{whiff_pct:{...hRank,percentile:5}}}]};
  assert.equal(hitter(data)[0].bucket,"Fastballs");
  data.selected_bucket="Breaking";
  assert.equal(hitter(data).length,0);
});
test("role requires existing qualification, minimum opportunities and full scope",()=>{
  const cell={pitch_type:"SL",status:"qualified",qualified:true,peer_count:25,sample:80,minimum:80,value:40,percentile:95};
  const data={query:{season:2026},arsenal:[{pitch_type:"SL",pitch_name:"Slider"}],pitch_roles:{reference_available:true,season:2026,minimum_peers:20,rows:[{metric:"whiff_pct",label:"Swing & Miss",cells:[cell]}]}};
  assert.equal(pitcher(data)[0].pitch,"SL");
  cell.sample=79;assert.equal(pitcher(data).length,0);
  cell.sample=80;data.query.team="BOS";assert.equal(pitcher(data).length,0);
});
test("no forced findings, no redundant categories, at most three",()=>{
  const rows=[99,98,97,96,95,50,4].map((p,i)=>({label:String(i),family:i<2?"same":String(i),percentile:p,sample:100}));
  const chosen=choose(rows);
  assert.deepEqual(chosen.strengths.map(x=>x.percentile),[99,97,96]);
  assert.equal(chosen.investigate.length,1);
  assert.deepEqual(choose([{percentile:50}]),{strengths:[],investigate:[]});
  assert.equal(eligibleRank({...hRank,percentile:null},100,20,"pa","minimum_pa"),false);
});

test("backup strength only if no primary; minimum 75; retain qualification",()=>{
 const candidate=p=>({label:String(p),family:String(p),percentile:p,sample:100});
 assert.deepEqual(choose([74.9,77,82,15].map(candidate)).strengths.map(x=>x.percentile),[82]);
 assert.deepEqual(choose([85,82].map(candidate)).strengths.map(x=>x.percentile),[85]);
 assert.equal(choose([74.9].map(candidate)).strengths.length,0);
 const data={stats:{discipline:{whiff_pct:{status:"ok",value:.15,denominator:20}}},percentiles:{whiff_pct:{...hRank,percentile:78}}};
 assert.equal(choose(hitter(data)).strengths.length,1);
 data.stats.discipline.whiff_pct.denominator=19;
 assert.equal(choose(hitter(data)).strengths.length,0);
});

test("backup concern only if no primary and retains sample gates",()=>{
 const c=p=>({label:String(p),family:String(p),percentile:p,sample:100});
 assert.deepEqual(choose([25,20,25.1,80].map(c)).investigate.map(x=>x.percentile),[20]);
 assert.deepEqual(choose([15,20].map(c)).investigate.map(x=>x.percentile),[15]);
 assert.equal(choose([25.1].map(c)).investigate.length,0);
 const data={overall:{whiff_pct:12,percentiles:{whiff_pct:{...pRank,percentile:22}}},finding_sample_counts:{swings:20}};
 assert.equal(choose(pitcher(data)).investigate[0].label,"Whiff%");
 data.finding_sample_counts.swings=19;
 assert.equal(choose(pitcher(data)).investigate.length,0);
});
