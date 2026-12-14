/* Legacy project-only entrypoint. The weekly workflow calls read_daily.cjs. */
require('./read_daily.cjs').read(process.argv[2],true).catch(e=>{
 console.error('Project-card snapshot unavailable:',e.name);process.exitCode=1
});
