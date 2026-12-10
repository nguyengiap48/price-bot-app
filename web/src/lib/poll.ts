// Trang sản phẩm mới thêm hỏi lại API cho tới khi có giá, nhưng không vô hạn
// (worker có thể chưa chạy): dừng sau MAX_PENDING_POLLS lần (~2 phút).
export const MAX_PENDING_POLLS = 40
export const PENDING_POLL_MS = 3000

export function nextPollDelay(status: string | undefined, polls: number): number | false {
  return status === 'pending' && polls < MAX_PENDING_POLLS ? PENDING_POLL_MS : false
}
