#pragma once

#include <cstdint>
#include <set>

namespace qvideo {

// Which frames will not come: tells playback how far it may move on. Used by the
// testbed's client and by the simulation's.
class Missing {
 public:
  explicit Missing(uint32_t fps) : lostFrames_(kLostMs * fps / 1000) {}

  // A frame that will not come. Counted here and not by Playback, which moves past it
  // only once every older frame has arrived or been cancelled.
  void cancelled(uint64_t index) {
    if (!started_) {  // a small cancelled frame can be known before the large first one is complete
      cancelled_.insert(index);
    } else if (index > first_ && !settled_.count(index) && cancelled_.insert(index).second) {
      ++skipped_;
    }
  }

  // Frame `index` has arrived. How many frames right before it playback can move past:
  // cancelled frames and frames already here.
  // Under heavy loss a few resets never arrive (seen in the loopback test), so a frame
  // still missing kLostMs after a newer one counts as cancelled too.
  uint64_t before(uint64_t index) {
    uint64_t low = index;
    settled_.insert(index);
    if (!started_) {
      started_ = true;
      checked_ = first_ = index;
      cancelled_.erase(cancelled_.begin(), cancelled_.upper_bound(first_));
      skipped_ += cancelled_.size();
    }
    for (; checked_ + lostFrames_ < index; ++checked_) {
      cancelled(checked_);
    }
    if (!cancelled_.empty()) {
      const uint64_t first = *cancelled_.begin();
      while (low > first && (settled_.count(low - 1) || cancelled_.count(low - 1))) {
        --low;
      }
      for (auto it = cancelled_.lower_bound(low); it != cancelled_.end() && *it < index;) {
        settled_.insert(*it);
        it = cancelled_.erase(it);
      }
    }
    constexpr uint64_t kKeep = 1000;  // frames; far more than can be reordered
    if (index > kKeep) {
      settled_.erase(settled_.begin(), settled_.lower_bound(index - kKeep));
      cancelled_.erase(cancelled_.begin(), cancelled_.lower_bound(index - kKeep));
    }
    return index - low;
  }

  uint64_t skipped() const { return skipped_; }

 private:
  static constexpr uint64_t kLostMs = 2000;
  uint64_t lostFrames_;
  bool started_{false};           // the first frame is here
  uint64_t checked_{0};           // frames below this one are settled or cancelled
  uint64_t first_{0};             // the first frame received
  uint64_t skipped_{0};           // frames given up
  std::set<uint64_t> settled_;    // frames received or cancelled
  std::set<uint64_t> cancelled_;  // frames reset by the sender, playback not yet told
};

}  // namespace qvideo
