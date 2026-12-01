(function(){
    "use strict";

    class TrackLocalTimeline{
        constructor(options = {}){
            this.now = typeof options.now === "function"
                ? options.now
                : () => performance.now();
            this.requestFrame = typeof options.requestFrame === "function"
                ? options.requestFrame
                : callback => window.requestAnimationFrame(callback);
            this.cancelFrame = typeof options.cancelFrame === "function"
                ? options.cancelFrame
                : frame => window.cancelAnimationFrame(frame);
            this.trackId = "";
            this.streamRevision = 0;
            this.positionAnchor = 0;
            this.duration = 0;
            this.clockAnchor = this.now();
            this.running = false;
            this.buffering = false;
            this.repeatOne = false;
            this.frame = 0;
            this.render = null;
        }

        position(){
            const delta = this.running && !this.buffering
                ? Math.max(0,(this.now() - this.clockAnchor) / 1000)
                : 0;
            const value = this.positionAnchor + delta;
            if(this.repeatOne && this.running && this.duration > 0){
                return value % this.duration;
            }
            return this.duration > 0
                ? Math.min(value,this.duration)
                : value;
        }

        snapshot(){
            return {
                track_id:this.trackId,
                stream_revision:this.streamRevision,
                position:this.position(),
                duration:this.duration,
                paused:!this.running
            };
        }

        applyState(state){
            const previousPosition = this.position();
            const trackId = String(state && state.track_id || "");
            const streamRevision = Math.max(
                0,
                Number(state && state.stream_revision) || 0
            );
            const nextDuration = Math.max(
                0,
                Number(state && state.duration) || 0
            );
            const discontinuity =
                !this.trackId ||
                trackId !== this.trackId ||
                streamRevision !== this.streamRevision;

            this.trackId = trackId;
            this.streamRevision = streamRevision;
            this.repeatOne = state?.repeat_mode === 'one';
            if(nextDuration > 0){
                this.duration = nextDuration;
            }
            this.positionAnchor = discontinuity
                ? Math.max(0,Number(state && state.position) || 0)
                : previousPosition;
            if(this.duration > 0){
                this.positionAnchor = Math.min(
                    this.positionAnchor,
                    this.duration
                );
            }
            this.clockAnchor = this.now();
            this.running = !(state && state.paused === true);
            return this.snapshot();
        }

        setPaused(paused){
            this.positionAnchor = this.position();
            this.clockAnchor = this.now();
            this.running = paused !== true;
            return this.snapshot();
        }

        setBuffering(buffering){
            this.positionAnchor = this.position();
            this.clockAnchor = this.now();
            this.buffering = buffering === true;
            return this.snapshot();
        }

        seek(position){
            this.positionAnchor = Math.max(0,Number(position) || 0);
            if(this.duration > 0){
                this.positionAnchor = Math.min(
                    this.positionAnchor,
                    this.duration
                );
            }
            this.clockAnchor = this.now();
            return this.snapshot();
        }

        start(render){
            if(typeof render === "function"){
                this.render = render;
            }
            if(this.frame || !this.render){
                return;
            }

            const tick = () => {
                this.frame = 0;
                this.render(this.snapshot());
                this.frame = this.requestFrame(tick);
            };

            this.frame = this.requestFrame(tick);
        }

        stop(){
            if(this.frame){
                this.cancelFrame(this.frame);
                this.frame = 0;
            }
        }
    }

    window.MusicTrackTimeline = TrackLocalTimeline;
})();
