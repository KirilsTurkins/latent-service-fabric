package dev.latent.guest;
import dev.latent.generated.Bindings;
public final class PageCheck {
 static void denied(Runnable r){try{r.run();throw new AssertionError("accepted");}catch(IllegalStateException expected){}}
 private static void checkSharedBorrow() {
  Resource socket = new Resource(23, -1, 2) { };
  if (socket.borrow() != 23 || socket.borrow() != 23) throw new AssertionError("borrowed handle changed");
  denied(socket::borrow);
  denied(socket::consume);
  denied(socket::close);
  socket.releaseBorrow();
  denied(socket::consume);
  socket.releaseBorrow();
  if (socket.consume() != 23) throw new AssertionError("lost last connection handle");
  denied(socket::borrow);
  denied(socket::releaseBorrow);
 }

 public static void main(String[] a){
  checkSharedBorrow();
  State.Query q=State.acquireQuery().value(); State.Page p=q.scan(new byte[0],1L,Option.none()).value(); Resource raw=Bindings.page;
  raw.borrow(); denied(p::close); denied(q::close); raw.releaseBorrow(); p.close(); q.close();
  q=State.acquireQuery().value(); p=q.scan(new byte[0],1L,Option.none()).value(); State.Query held=q; State.Page page=p;
  Wire.fail=true; denied(page::close); Wire.fail=false; denied(page::close); denied(held::close);
  System.out.println("page ownership checks passed");
 }}